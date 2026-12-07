import logging
import os
from dataclasses import dataclass

from opentelemetry import metrics, trace
from opentelemetry._logs import set_logger_provider
from opentelemetry.exporter.otlp.proto.grpc._log_exporter import OTLPLogExporter
from opentelemetry.exporter.otlp.proto.grpc.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.logging.handler import LoggingHandler
from opentelemetry.sdk._logs import LoggerProvider
from opentelemetry.sdk._logs.export import BatchLogRecordProcessor
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
from opentelemetry.sdk.metrics.view import ExplicitBucketHistogramAggregation, View
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor


@dataclass
class TelemetriaRuntime:
    tracer_provider: TracerProvider
    meter_provider: MeterProvider
    logger_provider: LoggerProvider

    def force_flush(self) -> bool:
        """Entrega lotes em um intervalo previsível sem enviar evento por evento."""
        return (
            self.tracer_provider.force_flush(5_000)
            and self.meter_provider.force_flush(5_000)
            and self.logger_provider.force_flush(5_000)
        )

    def shutdown(self) -> None:
        """Entrega os lotes pendentes antes de encerrar o processo."""
        self.meter_provider.shutdown()
        self.logger_provider.shutdown()
        self.tracer_provider.shutdown()


_runtime: TelemetriaRuntime | None = None


def configurar_telemetria(nome_servico: str) -> TelemetriaRuntime:
    global _runtime
    if _runtime is not None:
        return _runtime

    resource = Resource.create(
        {
            "service.name": nome_servico,
            "service.version": os.getenv("SERVICE_VERSION", "1.0.0"),
            "deployment.environment.name": os.getenv("DEPLOYMENT_ENV", "dev"),
        }
    )

    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(
        BatchSpanProcessor(
            OTLPSpanExporter(
                endpoint=os.getenv(
                    "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT", "localhost:4327"
                ),
                insecure=True,
            )
        )
    )
    trace.set_tracer_provider(tracer_provider)

    metric_reader = PeriodicExportingMetricReader(
        OTLPMetricExporter(
            endpoint=os.getenv(
                "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", "localhost:4317"
            ),
            insecure=True,
        ),
        export_interval_millis=5_000,
    )
    banco_central_view = View(
        instrument_name="pix_banco_central_duracao",
        aggregation=ExplicitBucketHistogramAggregation(
            boundaries=(0.05, 0.1, 0.2, 0.3, 0.5, 1.0)
        ),
    )
    meter_provider = MeterProvider(
        resource=resource,
        metric_readers=[metric_reader],
        views=[banco_central_view],
    )
    metrics.set_meter_provider(meter_provider)

    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(
        BatchLogRecordProcessor(
            OTLPLogExporter(
                endpoint=os.getenv(
                    "OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", "localhost:4337"
                ),
                insecure=True,
            )
        )
    )
    set_logger_provider(logger_provider)

    logger_pix = logging.getLogger("pix")
    logger_pix.setLevel(logging.INFO)
    if not any(getattr(handler, "pix_otel", False) for handler in logger_pix.handlers):
        handler = LoggingHandler(
            level=logging.INFO, logger_provider=logger_provider
        )
        handler.pix_otel = True
        logger_pix.addHandler(handler)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    _runtime = TelemetriaRuntime(
        tracer_provider=tracer_provider,
        meter_provider=meter_provider,
        logger_provider=logger_provider,
    )
    return _runtime
