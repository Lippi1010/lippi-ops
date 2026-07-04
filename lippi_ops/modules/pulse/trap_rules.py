"""Dell storage SNMP Trap classification helpers."""

RECOVERY_KEYWORDS = (
    'clear', 'cleared', 'resolve', 'resolved', 'restore', 'restored',
    'normal', 'healthy', 'ok', 'recovered', 'recover', 'back to normal',
)

CRITICAL_KEYWORDS = (
    'critical', 'fatal', 'major', 'severe', 'failure', 'fault', 'failed',
    'degraded', 'panic', 'down', 'offline', 'lost', 'unavailable',
    'replace', 'battery fault', 'controller fault',
)

WARNING_KEYWORDS = (
    'warning', 'minor', 'alert', 'attention', 'threshold', 'high', 'low',
    'notice', 'predictive', 'marginal',
)

MODEL_KEYWORDS = (
    ('powerstore', 'Dell PowerStore'),
    ('unity', 'Dell Unity'),
    ('emc unity', 'Dell Unity'),
    ('dell emc', 'Dell Storage'),
    ('dell', 'Dell Storage'),
    ('emc', 'Dell Storage'),
)

TRAP_OID_LABELS = {
    '1.3.6.1.4.1.1139': 'Dell EMC Storage Trap',
    '1.3.6.1.4.1.674': 'Dell Enterprise Trap',
    '1.3.6.1.6.3.1.1.5': 'SNMP Generic Notification',
}


def classify_trap(message: str, detail: str = '', trap_oid: str = '') -> dict:
    """Return normalized product/severity/recovery metadata for a trap."""
    text = f'{message}\n{detail}\n{trap_oid}'
    lowered = text.lower()

    product = 'Storage Trap'
    for keyword, label in MODEL_KEYWORDS:
        if keyword in lowered:
            product = label
            break

    oid_label = next((label for prefix, label in TRAP_OID_LABELS.items() if trap_oid.startswith(prefix)), '')
    is_recovery = any(keyword in lowered for keyword in RECOVERY_KEYWORDS)

    if is_recovery:
        severity = 'info'
    elif any(keyword in lowered for keyword in CRITICAL_KEYWORDS):
        severity = 'critical'
    elif any(keyword in lowered for keyword in WARNING_KEYWORDS):
        severity = 'warning'
    else:
        severity = 'info'

    return {
        'product': product,
        'oid_label': oid_label,
        'severity': severity,
        'is_recovery': is_recovery,
    }
