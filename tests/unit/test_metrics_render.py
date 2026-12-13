from reglens.api.metrics import BUCKETS, Metrics


def test_histogram_buckets_are_cumulative():
    m = Metrics()
    m.observe_request("GET", "/health", 200, 0.07)
    m.observe_request("GET", "/health", 200, 3.0)
    text = m.render()
    assert 'le="0.05"} 0' in text
    assert 'le="0.1"} 1' in text
    assert 'le="5"} 2' in text
    assert 'le="+Inf"} 2' in text
    assert len(BUCKETS) + 1 == text.count("reglens_http_request_duration_seconds_bucket")


def test_label_values_are_escaped():
    m = Metrics()
    m.inc("x_total", "help", path='a"b\\c')
    assert 'x_total{path="a\\"b\\\\c"} 1' in m.render()
