from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from docuware import structs, utils

if TYPE_CHECKING:
    from docuware.organization import Organization

log = logging.getLogger(__name__)


class MyTasks:
    """Not working!"""

    def __init__(self, config: dict, organization: Organization):
        self.organization = organization
        self.endpoints = structs.Endpoints(config)
        self._tasks = None
        self.count = 0
        self.timestamp = None
        self.refresh()

    def refresh(self):
        result = self.organization.client.conn.get_json(self.endpoints["myTasks"])
        self._tasks = iter(result.get("Task", []))
        self.count = result.get("Count", 0)
        self.timestamp = utils.datetime_from_string(result.get("TimeStamp"))

    def __iter__(self):
        return self

    def __next__(self):
        if self._tasks:
            return next(self._tasks)
        else:
            raise StopIteration
