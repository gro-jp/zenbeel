# SPDX-License-Identifier: MIT OR Apache-2.0
"""Deterministic installation configuration shared by native, Docker and Kubernetes."""
import base64
import json
import os
from pathlib import Path
import plistlib
import secrets
import socket

POSTGRES_IMAGE = 'pgvector/pgvector:pg17'
CLICKSTACK_IMAGE = 'clickhouse/clickstack-all-in-one:2.40.0'

def target(system, machine):
    arch = {'x86_64': 'x86_64', 'aarch64': 'aarch64', 'arm64': 'aarch64'}.get(machine)
    suffix = {'Darwin': 'apple-darwin', 'Linux': 'unknown-linux-musl'}.get(system)
    if not arch or not suffix: raise ValueError(f'Unsupported platform: {system}/{machine}')
    return f'{arch}-{suffix}'

def free_port():
    with socket.socket() as listener:
        listener.bind(('127.0.0.1', 0))
        return listener.getsockname()[1]

def settings(path, port=7140):
    path = Path(path)
    if path.is_symlink(): raise ValueError('Refusing a symlink for installation secrets')
    if path.exists():
        value = json.loads(path.read_text())
        required = {'port', 'postgres_port', 'otlp_port', 'clickstack_port', 'postgres_password', 'app_password', 'otlp_key'}
        if not required.issubset(value): raise ValueError('Incomplete installation settings; refusing to replace secrets')
        if any(not isinstance(value[key], str) or len(value[key]) < 48 for key in ['postgres_password', 'app_password', 'otlp_key']): raise ValueError('Invalid saved credentials')
        if any(not isinstance(value[key], int) or not 1 <= value[key] <= 65535 for key in ['port', 'postgres_port', 'otlp_port', 'clickstack_port']): raise ValueError('Invalid saved port')
        path.chmod(0o600)
        return value
    if not 1 <= port <= 65535: raise ValueError('Invalid HTTP port')
    ports = {port}
    while len(ports) < 4: ports.add(free_port())
    ports.remove(port)
    database, otlp, ui = sorted(ports)
    value = dict(project=os.environ.get('ZENBEEL_PROJECT', 'zenbeel'), port=port, postgres_port=database, otlp_port=otlp, clickstack_port=ui,
                 postgres_password=secrets.token_hex(32), app_password=secrets.token_hex(32), otlp_key=secrets.token_hex(32))
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with path.open('x') as output:
        os.chmod(path, 0o600)
        json.dump(value, output, indent=2)
        output.write('\n')
    return value

def environment(config, root, container=False):
    db = 'postgres:5432' if container else f'127.0.0.1:{config["postgres_port"]}'
    otlp = 'clickstack:4318' if container else f'127.0.0.1:{config["otlp_port"]}'
    return {'DATABASE_URL': f'postgres://zenbeel:{config["postgres_password"]}@{db}/zenbeel',
            'ZENBEEL_DB_PASSWORD': config['app_password'], 'ZENBEEL_DATA_DIR': str(root),
            'ZENBEEL_PORT': '7140' if container else str(config['port']),
            'ZENBEEL_CONTAINER': '1' if container else '0',
            'OTEL_EXPORTER_OTLP_HTTP_ENDPOINT': f'http://{otlp}', 'ZENBEEL_OTLP_KEY': config['otlp_key']}

def systemd(prefix, root, python):
    for value in [prefix, root, python]:
        if any(c in value for c in '\n\r"%'): raise ValueError('Unsafe systemd path')
    return f'''# SPDX-License-Identifier: MIT OR Apache-2.0
[Unit]
Description=Zenbeel local file library
Requires=zenbeel-infra.service
After=zenbeel-infra.service network-online.target
[Service]
Type=simple
User=zenbeel
Group=zenbeel
ExecStart="{python}" "{prefix}/scripts/install/manage.py" serve --root "{root}" --prefix "{prefix}"
Restart=on-failure
RestartSec=5
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectSystem=strict
ProtectHome=true
ReadWritePaths="{root}"
TimeoutStopSec=30
[Install]
WantedBy=multi-user.target
'''

def launchd(prefix, root, python):
    return plistlib.dumps({'Label': 'org.zenbeel.server', 'ProgramArguments': [python, f'{prefix}/scripts/install/manage.py', 'native', '--root', str(root), '--prefix', str(prefix)],
                          'RunAtLoad': True, 'KeepAlive': True, 'ThrottleInterval': 10, 'Umask': 0o077,
                          'StandardOutPath': f'{root}/server.log', 'StandardErrorPath': f'{root}/server.log',
                          'EnvironmentVariables': {'PATH': '/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin'}})

def kubernetes(config, image):
    namespace = 'zenbeel'
    def obj(kind, name, spec=None, **extra):
        api = 'v1' if kind in ['Namespace', 'Secret', 'Service', 'PersistentVolumeClaim'] else 'networking.k8s.io/v1' if kind == 'NetworkPolicy' else 'apps/v1'
        value = {'apiVersion': api, 'kind': kind, 'metadata': {'name': name, 'namespace': namespace, 'labels': {'app.kubernetes.io/part-of': 'zenbeel'}}}
        if spec is not None: value['spec'] = spec
        value.update(extra)
        return value
    items = [obj('Namespace', namespace)]
    env = environment(config, '/data', container=True)
    env['POSTGRES_PASSWORD'] = config['postgres_password']
    env['INGESTION_API_KEY'] = config['otlp_key']
    items.append(obj('Secret', 'zenbeel', type='Opaque', data={k: base64.b64encode(v.encode()).decode() for k, v in env.items()}))
    for name, size in [('zenbeel', '10Gi'), ('postgres', '5Gi'), ('clickstack', '10Gi')]:
        items.append(obj('PersistentVolumeClaim', name, {'accessModes': ['ReadWriteOnce'], 'resources': {'requests': {'storage': size}}}))
    for name, port in [('zenbeel', 7140), ('postgres', 5432), ('clickstack', 4318)]:
        ports = [{'name': 'http' if name != 'postgres' else 'postgres', 'port': port, 'targetPort': port}]
        if name == 'clickstack': ports.append({'name': 'ui', 'port': 8080, 'targetPort': 8080})
        items.append(obj('Service', name, {'type': 'ClusterIP', 'selector': {'app': name}, 'ports': ports}))
    for name, container_image, mount in [('postgres', POSTGRES_IMAGE, '/var/lib/postgresql/data'), ('clickstack', CLICKSTACK_IMAGE, '/var/lib/clickhouse'), ('zenbeel', image, '/data')]:
        container = {'name': name, 'image': container_image, 'imagePullPolicy': 'IfNotPresent', 'volumeMounts': [{'name': 'data', 'mountPath': mount}], 'resources': {'requests': {'cpu': '100m', 'memory': '128Mi' if name != 'clickstack' else '512Mi'}}}
        if name == 'postgres':
            container['env'] = [{'name': 'POSTGRES_USER', 'value': 'zenbeel'}, {'name': 'POSTGRES_DB', 'value': 'zenbeel'}, {'name': 'PGDATA', 'value': '/var/lib/postgresql/data/pgdata'}, {'name': 'POSTGRES_PASSWORD', 'valueFrom': {'secretKeyRef': {'name': 'zenbeel', 'key': 'POSTGRES_PASSWORD'}}}]
            probe = {'exec': {'command': ['pg_isready', '-U', 'zenbeel']}, 'periodSeconds': 5}
        elif name == 'clickstack':
            container['env'] = [{'name': 'INGESTION_API_KEY', 'valueFrom': {'secretKeyRef': {'name': 'zenbeel', 'key': 'INGESTION_API_KEY'}}}, {'name': 'HYPERDX_OTEL_BATCH_TIMEOUT', 'value': '1s'}]
            probe = {'tcpSocket': {'port': 4318}, 'periodSeconds': 5}
        else:
            container['env'] = [{'name': key, 'valueFrom': {'secretKeyRef': {'name': 'zenbeel', 'key': key}}} for key in environment(config, '/data', True)]
            container['securityContext'] = {'allowPrivilegeEscalation': False, 'readOnlyRootFilesystem': True, 'capabilities': {'drop': ['ALL']}}
            probe = {'exec': {'command': ['/usr/local/bin/zenbeel-server', '--healthcheck']}, 'periodSeconds': 5}
        container['readinessProbe'] = probe
        container['startupProbe'] = dict(probe, failureThreshold=120)
        pod = {'containers': [container], 'volumes': [{'name': 'data', 'persistentVolumeClaim': {'claimName': name}}], 'terminationGracePeriodSeconds': 30, 'automountServiceAccountToken': False}
        if name == 'zenbeel': pod['securityContext'] = {'runAsNonRoot': True, 'runAsUser': 10001, 'runAsGroup': 10001, 'fsGroup': 10001, 'fsGroupChangePolicy': 'OnRootMismatch'}
        items.append(obj('Deployment', name, {'replicas': 1, 'strategy': {'type': 'Recreate'}, 'selector': {'matchLabels': {'app': name}}, 'template': {'metadata': {'labels': {'app': name}}, 'spec': pod}}))
    items.append(obj('NetworkPolicy', 'internal', {'podSelector': {}, 'policyTypes': ['Ingress'], 'ingress': [{'from': [{'podSelector': {}}]}]}))
    return {'apiVersion': 'v1', 'kind': 'List', 'items': items}
