"""Multi-tenant database connection manager.

Manages a connection pool per clinic database. Pools are created lazily
and recycled after a period of inactivity.
"""
import os
import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Optional, Dict, Any
from sqlalchemy.ext.asyncio import create_async_engine, AsyncEngine, AsyncSession, async_sessionmaker
from sqlalchemy.pool import NullPool
from sqlalchemy import text
import logging

logger = logging.getLogger(__name__)

@dataclass
class ClinicDBConfig:
    """Configuration for a clinic's database connection."""
    clinic_id: str
    database_url: str
    pool_size: int = 5
    max_overflow: int = 10
    pool_timeout: int = 30
    pool_recycle: int = 1800  # 30 minutes

class ClinicDBManager:
    """Manages database connections for multiple clinics."""
    
    def __init__(self, control_plane_db_url: str):
        self.control_plane_db_url = control_plane_db_url
        self._engines: Dict[str, AsyncEngine] = {}
        self._session_factories: Dict[str, async_sessionmaker] = {}
        self._configs: Dict[str, ClinicDBConfig] = {}
        self._last_used: Dict[str, float] = {}
        self._cleanup_task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
    
    async def initialize(self):
        """Start background cleanup task."""
        self._cleanup_task = asyncio.create_task(self._cleanup_idle_pools())
        logger.info("ClinicDBManager initialized")
    
    async def shutdown(self):
        """Close all connections and stop cleanup task."""
        if self._cleanup_task:
            self._cleanup_task.cancel()
            try:
                await self._cleanup_task
            except asyncio.CancelledError:
                pass
        
        for clinic_id, engine in self._engines.items():
            await engine.dispose()
            logger.info(f"Disposed engine for clinic {clinic_id}")
        
        self._engines.clear()
        self._session_factories.clear()
        self._configs.clear()
        self._last_used.clear()
        logger.info("ClinicDBManager shut down")
    
    def _build_clinic_db_url(self, clinic_slug: str) -> str:
        """Build database URL for a clinic from control plane URL."""
        # Parse control plane URL and replace database name
        # postgresql://user:pass@host:port/control_db -> postgresql://user:pass@host:port/clinic_{slug}
        from urllib.parse import urlparse, urlunparse
        parsed = urlparse(self.control_plane_db_url)
        clinic_db_name = f"clinic_{clinic_slug.replace('-', '_')}"
        new_path = f"/{clinic_db_name}"
        return urlunparse(parsed._replace(path=new_path))
    
    async def get_clinic_config(self, clinic_id: str) -> ClinicDBConfig:
        """Get or create clinic database configuration."""
        if clinic_id in self._configs:
            return self._configs[clinic_id]
        
        # Fetch clinic slug from control plane database
        # For now, assume clinic_id is the slug or we can look it up
        # In production, query control plane DB for clinic slug
        clinic_slug = clinic_id  # This should be resolved from control plane
        
        database_url = self._build_clinic_db_url(clinic_slug)
        
        config = ClinicDBConfig(
            clinic_id=clinic_id,
            database_url=database_url,
        )
        self._configs[clinic_id] = config
        return config
    
    async def _create_engine(self, config: ClinicDBConfig) -> AsyncEngine:
        """Create async engine for a clinic."""
        # Use asyncpg driver
        async_url = config.database_url.replace("postgresql://", "postgresql+asyncpg://")
        
        engine = create_async_engine(
            async_url,
            pool_size=config.pool_size,
            max_overflow=config.max_overflow,
            pool_timeout=config.pool_timeout,
            pool_recycle=config.pool_recycle,
            pool_pre_ping=True,
            echo=os.getenv("SQL_ECHO", "false").lower() == "true",
        )
        return engine
    
    async def get_engine(self, clinic_id: str) -> AsyncEngine:
        """Get or create engine for a clinic."""
        async with self._lock:
            if clinic_id not in self._engines:
                config = await self.get_clinic_config(clinic_id)
                self._engines[clinic_id] = await self._create_engine(config)
                self._session_factories[clinic_id] = async_sessionmaker(
                    self._engines[clinic_id],
                    class_=AsyncSession,
                    expire_on_commit=False,
                )
                logger.info(f"Created engine for clinic {clinic_id}")
            
            self._last_used[clinic_id] = asyncio.get_event_loop().time()
            return self._engines[clinic_id]
    
    async def get_session_factory(self, clinic_id: str) -> async_sessionmaker:
        """Get session factory for a clinic."""
        await self.get_engine(clinic_id)
        return self._session_factories[clinic_id]
    
    @asynccontextmanager
    async def session(self, clinic_id: str):
        """Get a database session for a clinic."""
        factory = await self.get_session_factory(clinic_id)
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise
            finally:
                await session.close()
    
    @asynccontextmanager
    async def transaction(self, clinic_id: str):
        """Get a database transaction for a clinic."""
        factory = await self.get_session_factory(clinic_id)
        async with factory() as session:
            async with session.begin():
                yield session
    
    async def execute_raw(self, clinic_id: str, query: str, params: dict = None) -> Any:
        """Execute raw SQL on clinic database."""
        async with self.session(clinic_id) as session:
            result = await session.execute(text(query), params or {})
            return result
    
    async def health_check(self, clinic_id: str) -> bool:
        """Check if clinic database is accessible."""
        try:
            async with self.session(clinic_id) as session:
                await session.execute(text("SELECT 1"))
            return True
        except Exception as e:
            logger.error(f"Health check failed for clinic {clinic_id}: {e}")
            return False
    
    async def _cleanup_idle_pools(self):
        """Periodically dispose of idle connection pools."""
        while True:
            try:
                await asyncio.sleep(300)  # Check every 5 minutes
                now = asyncio.get_event_loop().time()
                idle_threshold = 600  # 10 minutes
                
                async with self._lock:
                    to_remove = [
                        clinic_id for clinic_id, last_used in self._last_used.items()
                        if now - last_used > idle_threshold
                    ]
                    
                    for clinic_id in to_remove:
                        if clinic_id in self._engines:
                            await self._engines[clinic_id].dispose()
                            del self._engines[clinic_id]
                            del self._session_factories[clinic_id]
                            del self._last_used[clinic_id]
                            logger.info(f"Disposed idle pool for clinic {clinic_id}")
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in pool cleanup: {e}")

# Global instance
_db_manager: Optional[ClinicDBManager] = None

def get_db_manager() -> ClinicDBManager:
    """Get the global database manager instance."""
    global _db_manager
    if _db_manager is None:
        control_plane_url = os.getenv("CONTROL_PLANE_DATABASE_URL")
        if not control_plane_url:
            raise RuntimeError("CONTROL_PLANE_DATABASE_URL not set")
        _db_manager = ClinicDBManager(control_plane_url)
    return _db_manager

async def init_db_manager():
    """Initialize the global database manager."""
    manager = get_db_manager()
    await manager.initialize()

async def shutdown_db_manager():
    """Shutdown the global database manager."""
    global _db_manager
    if _db_manager:
        await _db_manager.shutdown()
        _db_manager = None