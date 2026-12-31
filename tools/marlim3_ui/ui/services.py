"""Deprecated location: the services moved to ``app/services.py`` (and live on ``AppContext``).

Kept so that widgets can migrate one by one; new code imports from ``..app.services`` or
uses ``context().services``.
"""

from __future__ import annotations

from ..app.services import TPLPPL, Services, config_dir, data_dir, job_label, services, set_services

__all__ = ["TPLPPL", "Services", "config_dir", "data_dir", "job_label", "services", "set_services"]
