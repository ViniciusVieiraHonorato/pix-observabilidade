import logging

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
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor

def configurar_telemetria(nome_servico: str) -> None:
    # 1. Resource: identifica quem esta gerando os dados.
    resource = Resource.create({
        "service.name": nome_servico,
        "service.version": "0.1.0",
        "deployment.environment.name": "dev",
    })

    # 2. Traces
    tracer_provider = TracerProvider(resource=resource)
    tracer_provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(insecure=True)))
    trace.set_tracer_provider(tracer_provider)

    # 3. Metricas: exporta a cada 10 segundos.
    leitor = PeriodicExportingMetricReader(OTLPMetricExporter(insecure=True), export_interval_millis=10_000)
    metrics.set_meter_provider(MeterProvider(resource=resource, metric_readers=[leitor]))

    # 4. Logs: conecta o logging do Python ao OpenTelemetry.
    logger_provider = LoggerProvider(resource=resource)
    logger_provider.add_log_record_processor(BatchLogRecordProcessor(OTLPLogExporter(insecure=True)))
    set_logger_provider(logger_provider)

    logger_pix = logging.getLogger("pix")
    logger_pix.setLevel(logging.INFO)
    logger_pix.addHandler(LoggingHandler(level=logging.INFO, logger_provider=logger_provider))

    # Tambem mostra os logs no terminal, para voce acompanhar.
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
