// SPDX-License-Identifier: MIT OR Apache-2.0
use anyhow::Result;
use http::HeaderMap;
use opentelemetry::{
    KeyValue, global,
    propagation::Extractor,
    trace::{TraceContextExt, TracerProvider},
};
use opentelemetry_otlp::{WithExportConfig, WithHttpConfig};
use opentelemetry_sdk::{
    Resource,
    logs::SdkLoggerProvider,
    metrics::{PeriodicReader, SdkMeterProvider},
    propagation::TraceContextPropagator,
    trace::SdkTracerProvider,
};
use std::{collections::HashMap, time::Duration};
use tracing_opentelemetry::OpenTelemetrySpanExt;
use tracing_subscriber::{EnvFilter, layer::SubscriberExt, util::SubscriberInitExt};

pub struct Telemetry {
    traces: SdkTracerProvider,
    logs: SdkLoggerProvider,
    metrics: SdkMeterProvider,
}
impl Telemetry {
    pub fn init(endpoint: &str, key: &str) -> Result<Self> {
        let endpoint = endpoint.trim_end_matches('/');
        let headers = if key.is_empty() {
            HashMap::new()
        } else {
            HashMap::from([("authorization".to_owned(), key.to_owned())])
        };
        let resource = Resource::builder_empty()
            .with_service_name("zenbeel-server")
            .with_attribute(KeyValue::new("service.version", env!("CARGO_PKG_VERSION")))
            .build();
        let exporter = opentelemetry_otlp::SpanExporter::builder()
            .with_http()
            .with_endpoint(format!("{endpoint}/v1/traces"))
            .with_headers(headers.clone())
            .build()?;
        let traces = SdkTracerProvider::builder()
            .with_resource(resource.clone())
            .with_batch_exporter(exporter)
            .build();
        let exporter = opentelemetry_otlp::LogExporter::builder()
            .with_http()
            .with_endpoint(format!("{endpoint}/v1/logs"))
            .with_headers(headers.clone())
            .build()?;
        let logs = SdkLoggerProvider::builder()
            .with_resource(resource.clone())
            .with_batch_exporter(exporter)
            .build();
        let exporter = opentelemetry_otlp::MetricExporter::builder()
            .with_http()
            .with_endpoint(format!("{endpoint}/v1/metrics"))
            .with_headers(headers)
            .build()?;
        let reader = PeriodicReader::builder(exporter)
            .with_interval(Duration::from_secs(5))
            .build();
        let metrics = SdkMeterProvider::builder()
            .with_resource(resource)
            .with_reader(reader)
            .build();
        global::set_text_map_propagator(TraceContextPropagator::new());
        global::set_meter_provider(metrics.clone());
        global::set_tracer_provider(traces.clone());
        tracing_subscriber::registry()
            .with(EnvFilter::new("info,sqlx=warn,opentelemetry=off,opentelemetry_sdk=off,opentelemetry_otlp=off,reqwest=warn,hyper=warn"))
            .with(tracing_opentelemetry::layer().with_tracer(traces.tracer("zenbeel")))
            .with(opentelemetry_appender_tracing::layer::OpenTelemetryTracingBridge::new(&logs))
            .with(tracing_subscriber::fmt::layer().with_target(false))
            .try_init().map_err(|e| anyhow::anyhow!("Telemetry initialization failed: {e}"))?;
        Ok(Self {
            traces,
            logs,
            metrics,
        })
    }
    pub fn flush(&self) {
        let _ = self.traces.force_flush();
        let _ = self.logs.force_flush();
        let _ = self.metrics.force_flush();
    }
    pub fn shutdown(&self) {
        let _ = self.traces.shutdown();
        let _ = self.logs.shutdown();
        let _ = self.metrics.shutdown();
    }
}
struct Headers<'a>(&'a HeaderMap);
impl Extractor for Headers<'_> {
    fn get(&self, key: &str) -> Option<&str> {
        self.0.get(key)?.to_str().ok()
    }
    fn keys(&self) -> Vec<&str> {
        self.0.keys().map(|name| name.as_str()).collect()
    }
}
pub fn parent(span: &tracing::Span, headers: &HeaderMap) {
    let context = global::get_text_map_propagator(|p| p.extract(&Headers(headers)));
    let _ = span.set_parent(context);
}
pub fn traceparent(span: &tracing::Span) -> String {
    let context = span.context();
    let binding = context.span();
    let sc = binding.span_context();
    format!(
        "00-{}-{}-{:02x}",
        sc.trace_id(),
        sc.span_id(),
        sc.trace_flags().to_u8()
    )
}
pub fn record_request(route: &str, status: u16, seconds: f64) {
    let meter = global::meter("zenbeel.http");
    let attributes = [
        KeyValue::new("http.route", route.to_owned()),
        KeyValue::new("http.response.status_code", status as i64),
    ];
    meter
        .u64_counter("http.server.requests")
        .build()
        .add(1, &attributes);
    meter
        .f64_histogram("http.server.request.duration")
        .with_unit("s")
        .build()
        .record(seconds, &attributes);
}

pub fn record_client_event(platform: &str, event: &str, seconds: f64) {
    let meter = global::meter("zenbeel.rum");
    let attributes = [
        KeyValue::new("client.platform", platform.to_owned()),
        KeyValue::new("client.event", event.to_owned()),
    ];
    meter
        .u64_counter("client.events")
        .build()
        .add(1, &attributes);
    meter
        .f64_histogram("client.event.duration")
        .with_unit("s")
        .build()
        .record(seconds, &attributes);
}

#[cfg(test)]
mod tests {
    use super::*;
    use opentelemetry::{baggage::BaggageExt, propagation::TextMapPropagator};
    use opentelemetry_sdk::propagation::BaggagePropagator;

    #[test]
    fn sdk_rejects_oversized_baggage_before_parsing_members() {
        let mut headers = HeaderMap::new();
        let value = format!("safe=value,oversized={}", "x".repeat(8192));
        headers.insert("baggage", value.parse().unwrap());
        let context = BaggagePropagator::new().extract(&Headers(&headers));
        assert_eq!(context.baggage().len(), 0);
    }
}
