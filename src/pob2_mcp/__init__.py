"""Local MCP server for Path of Building Community for Path of Exile 2."""

from enum import StrEnum


class Access(StrEnum):
    READ_ONLY = "read-only"
    EDIT = "edit"
    ALL = "all"
