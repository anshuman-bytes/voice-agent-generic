# agent_factory.py

import asyncio
import time
import logging
import os
from typing import Dict, Any, Optional
from customer_context import identify_customer_from_room, load_customer_config

logger = logging.getLogger("smiledesk-agent")


class ConfigCache:
    """
    TTL-based cache for customer configurations.
    Reduces backend API calls and improves performance.
    """
    def __init__(self, ttl_seconds: int = 300):
        """
        Initialize config cache.
        
        Args:
            ttl_seconds: Time-to-live in seconds (default: 300 = 5 minutes)
        """
        self._cache: Dict[str, Dict[str, Any]] = {}
        self._timestamps: Dict[str, float] = {}
        self.ttl_seconds = ttl_seconds
        logger.info(f"ConfigCache initialized with TTL: {ttl_seconds}s")
    
    def get(self, customer_id: str) -> Optional[Dict[str, Any]]:
        """
        Get cached config if not expired.
        
        Args:
            customer_id: Customer identifier
            
        Returns:
            Cached config dict or None if expired/not found
        """
        if customer_id not in self._cache:
            return None
        
        # Check TTL
        age = time.time() - self._timestamps[customer_id]
        if age > self.ttl_seconds:
            # Expired - remove from cache
            logger.info(f"Cache expired for {customer_id} (age: {age:.1f}s)")
            del self._cache[customer_id]
            del self._timestamps[customer_id]
            return None
        
        logger.info(f"Cache hit for {customer_id} (age: {age:.1f}s)")
        return self._cache[customer_id]
    
    def set(self, customer_id: str, config: Dict[str, Any]):
        """
        Cache config with current timestamp.
        
        Args:
            customer_id: Customer identifier
            config: Configuration dictionary to cache
        """
        self._cache[customer_id] = config
        self._timestamps[customer_id] = time.time()
        logger.info(f"Config cached for {customer_id}")
    
    def clear(self, customer_id: Optional[str] = None):
        """
        Clear cache for specific customer or all.
        
        Args:
            customer_id: Specific customer to clear, or None for all
        """
        if customer_id:
            self._cache.pop(customer_id, None)
            self._timestamps.pop(customer_id, None)
            logger.info(f"Cache cleared for {customer_id}")
        else:
            self._cache.clear()
            self._timestamps.clear()
            logger.info("All cache cleared")
    
    def get_stats(self) -> Dict[str, Any]:
        """Get cache statistics."""
        return {
            "cached_customers": len(self._cache),
            "customer_ids": list(self._cache.keys()),
            "ttl_seconds": self.ttl_seconds
        }


# Global cache instance with TTL from environment variable
_config_cache = ConfigCache(ttl_seconds=int(os.getenv('CONFIG_CACHE_TTL', '300')))


class AgentFactory:
    """
    Factory for creating agent sessions with customer-specific configurations.
    Implements caching to reduce backend API calls.
    """
    
    @staticmethod
    async def create_agent(session_metadata):
        """
        Create agent session with customer config (cached or fetched).
        
        Args:
            session_metadata: Dict with 'org_id' and/or 'phone'
            
        Returns:
            AgentSession with customer_id and config
        """
        org_id = session_metadata.get("org_id")
        phone = session_metadata.get("phone")
        
        # Step 1: Identify customer
        if org_id:
            customer_id = org_id
        else:
            customer_id = await identify_customer_from_room(phone)
        logger.info(f"Creating agent for customer: {customer_id}")
        
        # Step 2: Try cache first
        customer_config = _config_cache.get(customer_id)
        
        if customer_config is None:
            # Cache miss - fetch from backend API
            logger.info(f"Cache miss for {customer_id}, fetching from backend API")
            customer_config = await load_customer_config(customer_id)
            
            # Cache the fetched config
            _config_cache.set(customer_id, customer_config)
            logger.info(f"Config fetched and cached for {customer_id}")
        
        # Step 3: Return agent session with config
        return AgentSession(customer_id, customer_config)
    
    @staticmethod
    def clear_cache(customer_id: Optional[str] = None):
        """
        Clear config cache for specific customer or all.
        
        Args:
            customer_id: Customer to clear, or None for all
        """
        _config_cache.clear(customer_id)
    
    @staticmethod
    def get_cache_stats() -> Dict[str, Any]:
        """Get cache statistics."""
        return _config_cache.get_stats()


class AgentSession:
    """
    Agent session object containing customer configuration.
    """
    def __init__(self, customer_id, config):
        self.customer_id = customer_id
        self.config = config
        # You can add more fields as needed, e.g. prompts, storage, etc.
