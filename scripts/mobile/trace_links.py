# SPDX-License-Identifier: MIT OR Apache-2.0
"""Match native requests to server routes without accepting unrelated spans."""

def correlated_routes(servers, clients):
    routes = set()
    for span in servers:
        client = clients.get((span.trace_id.hex(), span.parent_span_id.hex()))
        if client is None:
            continue
        server_values = {a.key: a.value.string_value for a in span.attributes}
        client_values = {a['key']: a.get('value', {}).get('stringValue') for a in client.get('attributes', [])}
        route = server_values.get('http.route')
        session = server_values.get('rum.sessionId')
        if route and session and route == client_values.get('http.route') and session == client_values.get('rum.sessionId'):
            routes.add(route)
    return routes
