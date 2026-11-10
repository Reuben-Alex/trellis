from trellis.rules import Finding, rule


@rule(id="dummy.blue-widget", severity="medium")
def blue_widget(ctx):
    return [
        Finding(message="Blue widgets fade.", evidence=i.instance_name, source_url="https://example.com/blue")
        for i in ctx.instances("dummy.widget")
        if i.answers.get("colour") == "blue"
    ]


@rule(id="dummy.broken", severity="info")
def broken(ctx):
    if ctx.instances("dummy.widget"):
        raise RuntimeError("boom")
    return []
