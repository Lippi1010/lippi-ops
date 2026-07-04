# Lippi Pulse Module

Lippi Pulse is the device monitoring and alerting module inside Lippi Ops.
It is no longer distributed or managed as a standalone platform in this package.

## Scope

- ICMP and iDRAC/SNMP device monitoring
- SNMP Trap receiving and diagnostics
- Alert center, acknowledgement, notes, and notification delivery
- Device grouping, import, category, and audit workflows

## Platform Ownership

Lippi Ops owns the shared platform shell, login, user management, page style,
versioning, backup, restore, and deployment lifecycle. Pulse keeps only
module-specific monitoring and notification settings.
