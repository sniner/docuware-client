from __future__ import annotations

import logging
import re
from typing import Any, Dict, Generator, Optional

import httpx

from . import errors, structs, types, utils

log = logging.getLogger(__name__)


class User:
    def __init__(
        self,
        name: Optional[str] = None,
        first_name: Optional[str] = None,
        last_name: Optional[str] = None,
        salutation: Optional[str] = None,
        email: Optional[str] = None,
        db_name: Optional[str] = None,
    ):
        self.salutation: Optional[str] = salutation
        self.email: Optional[str] = email
        self.db_name: Optional[str] = db_name
        self.organization: Optional[types.OrganizationP] = None
        self.id: str = ""
        self.endpoints: Optional[types.EndpointsP] = None
        self._first_name: Optional[str] = first_name
        self._last_name: Optional[str] = last_name
        self._full_name: Optional[str] = None
        self._active: Optional[bool] = None
        if name:
            self.name = name

    @property
    def name(self) -> str:
        if self._full_name:
            return self._full_name
        else:
            return " ".join([n for n in [self._first_name, self._last_name] if n])

    @name.setter
    def name(self, value: str) -> None:
        name = value
        if name:
            self._full_name = name
            parts = name.split(", ", 1)
            if len(parts) > 1:
                self._last_name = parts[0]
                self._first_name = parts[1]
            else:
                parts = name.split(" ", 1)
                if len(parts) > 1:
                    self._first_name = parts[0]
                    self._last_name = parts[1]
                else:
                    self._first_name = None
                    self._last_name = name
        else:
            self._full_name = None

    @property
    def first_name(self) -> Optional[str]:
        return self._first_name

    @first_name.setter
    def first_name(self, first_name: str) -> None:
        self._first_name = first_name
        self._full_name = None

    @property
    def last_name(self) -> Optional[str]:
        return self._last_name

    @last_name.setter
    def last_name(self, last_name: str) -> None:
        self._last_name = last_name
        self._full_name = None

    @property
    def groups(self) -> Generator[Group, None, None]:
        if self.organization and self.endpoints:
            result = self.organization.client.conn.get_json(self.endpoints["groups"])
            return (
                Group.from_response(g, self.organization) for g in result.get("Item", [])
            )
        else:
            return (Group("") for _ in [])

    def make_db_name(self) -> str:
        n = "".join([n for n in [self._last_name, self._first_name] if n]) or self.name
        n = re.sub(r"[^A-Za-z0-9]", "", n) or str(id(self))
        return n[0:8].upper()

    @staticmethod
    def from_response(response: Dict, organization: types.OrganizationP) -> User:
        u = User(
            salutation=response.get("Salutation"),
            email=response.get("EMail"),
        )
        u._full_name = response.get("Name")
        u._first_name = response.get("FirstName")
        u._last_name = response.get("LastName")
        u.id = str(response.get("Id") or "")
        u.db_name = response.get("DBName")
        u._active = response.get("Active")
        u.endpoints = structs.Endpoints(response)
        u.organization = organization
        return u

    def as_dict(self, overrides: Optional[Dict[str, Any]] = None) -> Dict[str, str]:
        d = {
            item[0]: item[1]
            for item in [
                ("Name", self.name),
                ("FirstName", self.first_name),
                ("LastName", self.last_name),
                ("Salutation", self.salutation),
                ("EMail", self.email),
                ("Id", self.id),
                ("DBName", self.db_name),
                ("Active", self.active),
            ]
            if item[1] is not None and item[1] != ""
        }
        if overrides:
            return {**d, **overrides}
        else:
            return d

    @property
    def active(self) -> bool:
        return True if self._active else False

    @active.setter
    def active(self, state: bool) -> None:
        if self.active != state:
            if not self.id or not self.organization:
                raise errors.UserOrGroupError(f"Not a registered user: {self}")
            body = self.as_dict(overrides={"Active": state})
            try:
                _result = self.organization.conn.post_json(
                    self.organization.endpoints["userInfo"],
                    json=body,
                )
            except (httpx.HTTPError, errors.ResourceError) as exc:
                raise errors.UserOrGroupError(
                    f"Unable to set activation status of user {self}: {exc}",
                ) from exc
            else:
                self._active = state

    def add_to_group(self, group: types.GroupP) -> bool:
        return group.add_user(self)

    def remove_from_group(self, group: types.GroupP) -> bool:
        return group.remove_user(self)

    def __str__(self) -> str:
        return f"{self.__class__.__name__} '{self.name}' [{self.id}]"

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(name='{self.name}', id='{self.id}')"


class Users(types.UsersP):
    def __init__(self, organization: types.OrganizationP):
        self.organization = organization

    def __iter__(self) -> Generator[types.UserP, None, None]:
        result = self.organization.conn.get_json(self.organization.endpoints["users"])
        return (
            User.from_response(user, self.organization) for user in result.get("User", [])
        )

    def __getitem__(self, key: str) -> types.UserP:
        return structs.first_item_by_id_or_name(self, key, required=True)

    def get(
        self,
        key: str,
        default: Optional[types.UserP] = None,
    ) -> Optional[types.UserP]:
        return structs.first_item_by_id_or_name(self, key, default=default)

    def add(
        self,
        user: types.UserP,
        password: Optional[str] = None,
    ) -> Optional[types.UserP]:
        headers = {
            "Content-Type": "application/vnd.docuware.platform.createorganizationuser+json",
        }
        body = user.as_dict()
        if "DBName" not in body:
            body["DBName"] = user.make_db_name()
        body["Password"] = password or utils.random_password()
        try:
            _result = self.organization.conn.post_json(
                self.organization.endpoints["userInfo"],
                headers=headers,
                json=body,
            )
        except (httpx.HTTPError, errors.ResourceError) as exc:
            raise errors.UserOrGroupError(f"Unable to create user {user}: {exc}") from exc
        # The API response does not reliably return the created user object,
        # so we search the updated user list by DBName to return the new user.
        for item in self:
            if getattr(item, "db_name", None) == body.get("DBName"):
                return item
        return None


class Group:
    def __init__(self, name: str):
        self.name = name
        self.id: str = ""
        self.organization: Optional[types.OrganizationP] = None
        self.endpoints: Optional[types.EndpointsP] = None

    @staticmethod
    def from_response(response: Dict, organization: types.OrganizationP) -> Group:
        g = Group(name=response.get("Name") or "")
        g.id = str(response.get("Id") or "")
        g.endpoints = structs.Endpoints(response)
        g.organization = organization
        return g

    @property
    def users(self) -> Generator[User, None, None]:
        if not self.organization or not self.endpoints:
            return (User("") for _ in [])
        result = self.organization.client.conn.get_json(self.endpoints["users"])
        return (User.from_response(u, self.organization) for u in result.get("User", []))

    def _set_user_membership(self, user: types.UserP, include: bool) -> bool:
        if not self.id:
            raise errors.UserOrGroupError("Not a registered group")
        if not self.organization:
            raise errors.UserOrGroupError("Group not bound to an organization")
        if not user.id:
            raise errors.UserOrGroupError("Not a registered user")

        headers = {"Accept": "application/json", "Content-Type": "application/json"}

        body = {"Ids": [self.id], "OperationType": "Add" if include else "Remove"}

        try:
            # conn.put() raises on any non-2xx status, so reaching the
            # return below means the server accepted the change.
            _result = self.organization.conn.put(
                "/DocuWare/Platform/Organization/UserGroups",
                headers=headers,
                params={"UserId": user.id},
                json=body,
            )
        except (httpx.HTTPError, errors.ResourceError) as exc:
            log.warning("Changing group membership of user %s failed: %s", user, exc)
            return False
        return True

    def add_user(self, user: types.UserP) -> bool:
        return self._set_user_membership(user, include=True)

    def remove_user(self, user: types.UserP) -> bool:
        return self._set_user_membership(user, include=False)

    def __str__(self) -> str:
        return f"{self.__class__.__name__} '{self.name}' [{self.id}]"

    def __repr__(self) -> str:
        return f"{self.__class__.__name__}(name='{self.name}', id='{self.id}')"


class Groups:
    def __init__(self, organization: types.OrganizationP):
        self.organization = organization

    def __iter__(self) -> Generator[types.GroupP, None, None]:
        result = self.organization.client.conn.get_json(
            self.organization.endpoints["groups"],
        )
        return (
            Group.from_response(group, self.organization)
            for group in result.get("Item", [])
        )

    def __getitem__(self, key: str) -> types.GroupP:
        return structs.first_item_by_id_or_name(self, key, required=True)

    def get(
        self,
        key: str,
        default: Optional[types.GroupP] = None,
    ) -> Optional[types.GroupP]:
        return structs.first_item_by_id_or_name(self, key, default=default)
