"""Prometheus exposition for bounded, process-local operational metrics."""
from . import net, observe


def _label(value):
    escaped = value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')
    return f'"{escaped}"'


def exposition():
    routes = observe.route_stats()
    sources = net.all_stats()
    lines = []

    def family(name, kind, samples):
        lines.append(f"# TYPE {name} {kind}")
        lines.extend(f"{name}{label} {value}" for label, value in samples if value is not None)

    def route_samples(field):
        return [(f'{{route={_label(route)}}}', data[field]) for route, data in routes.items()]

    def source_samples(field):
        return [(f'{{source={_label(source)}}}', data[field]) for source, data in sources.items()]

    family("internrank_http_requests_total", "counter", route_samples("requests"))
    family("internrank_http_errors_total", "counter", route_samples("errors"))
    family("internrank_http_latency_p95_milliseconds", "gauge", route_samples("p95_ms"))
    family("internrank_source_success_total", "counter", source_samples("ok"))
    family("internrank_source_failures_total", "counter", source_samples("failed"))
    family("internrank_source_http_503_total", "counter", source_samples("http_503"))
    family("internrank_source_latency_p95_milliseconds", "gauge", source_samples("latency_ms_p95"))
    family("internrank_source_breaker_open", "gauge",
           [(f'{{source={_label(source)}}}', int(data["breaker"] == "open")) for source, data in sources.items()])
    return "\n".join(lines) + "\n"
