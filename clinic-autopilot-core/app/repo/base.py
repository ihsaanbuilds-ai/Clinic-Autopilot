"""Base repository with common database operations."""
from abc import ABC
from typing import Any, Dict, List, Optional, TypeVar, Generic
from datetime import datetime, date
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import text, select, insert, update, delete
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.database import get_db_manager
from app.core.middleware import require_clinic_id

T = TypeVar('T')

class BaseRepository(Generic[T], ABC):
    """Base repository with clinic-scoped database access."""
    
    def __init__(self):
        self._clinic_id: Optional[str] = None
    
    @property
    def clinic_id(self) -> str:
        """Get current clinic ID from context."""
        if self._clinic_id:
            return self._clinic_id
        return require_clinic_id()
    
    def set_clinic_id(self, clinic_id: str):
        """Override clinic ID (for testing or background jobs)."""
        self._clinic_id = clinic_id
    
    async def _execute(self, query: str, params: Dict = None) -> Any:
        """Execute raw query in clinic database."""
        db_manager = get_db_manager()
        return await db_manager.execute_raw(self.clinic_id, query, params)
    
    async def _fetch_one(self, query: str, params: Dict = None) -> Optional[Dict]:
        """Fetch single row as dict."""
        result = await self._execute(query, params)
        row = result.first()
        return dict(row._mapping) if row else None
    
    async def _fetch_all(self, query: str, params: Dict = None) -> List[Dict]:
        """Fetch all rows as list of dicts."""
        result = await self._execute(query, params)
        return [dict(row._mapping) for row in result]
    
    async def _execute_insert(self, query: str, params: Dict = None) -> int:
        """Execute insert and return lastrowid."""
        result = await self._execute(query, params)
        return result.lastrowid
    
    async def _execute_update(self, query: str, params: Dict = None) -> int:
        """Execute update/delete and return rowcount."""
        result = await self._execute(query, params)
        return result.rowcount

# Convenience functions for common patterns
async def fetch_one(query: str, params: Dict = None, clinic_id: str = None) -> Optional[Dict]:
    """Fetch one row from clinic database."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    db_manager = get_db_manager()
    result = await db_manager.execute_raw(clinic_id, query, params)
    row = result.first()
    return dict(row._mapping) if row else None

async def fetch_all(query: str, params: Dict = None, clinic_id: str = None) -> List[Dict]:
    """Fetch all rows from clinic database."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    db_manager = get_db_manager()
    result = await db_manager.execute_raw(clinic_id, query, params)
    return [dict(row._mapping) for row in result]

async def execute(query: str, params: Dict = None, clinic_id: str = None) -> int:
    """Execute query and return rowcount."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    db_manager = get_db_manager()
    result = await db_manager.execute_raw(clinic_id, query, params)
    return result.rowcount

async def execute_insert(query: str, params: Dict = None, clinic_id: str = None) -> int:
    """Execute insert and return lastrowid."""
    if clinic_id is None:
        clinic_id = require_clinic_id()
    db_manager = get_db_manager()
    result = await db_manager.execute_raw(clinic_id, query, params)
    return result.lastrowid