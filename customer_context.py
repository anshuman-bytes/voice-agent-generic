"""
Organization Context Module for Multi-Tenant Agent Support

This module provides utilities for managing organization context in the LiveKit agent.
It handles organization identification, configuration loading, and provides helper
functions for organization-specific operations.

Key Functions:
- identify_customer_from_phone(): Determine org_id from phone
- load_org_config(): Load full organization configuration from backend API
- get_recording_url(): Generate organization-specific recording URL
"""

import os
import logging
import aiohttp
import asyncio
from typing import Optional, Dict, Any
import hashlib

logger = logging.getLogger("smiledesk-agent")

# Backend API configuration
BACKEND_API = os.getenv("BACKEND_API", "http://localhost:8000")
INTERNAL_API_KEY = os.getenv("INTERNAL_API_KEY", "")

# API timeout configuration (in seconds)
API_TIMEOUT = int(os.getenv("API_TIMEOUT", "10"))
API_RETRY_MAX_ATTEMPTS = int(os.getenv("API_RETRY_MAX_ATTEMPTS", "3"))
API_RETRY_INITIAL_DELAY = float(os.getenv("API_RETRY_INITIAL_DELAY", "1.0"))

# Azure storage defaults
DEFAULT_AZURE_CONTAINER = "dental"
DEFAULT_AZURE_BASE_URL = "https://oaipublic.blob.core.windows.net"


async def identify_org_from_room(
    room_name: str,
    phone: Optional[str] = None
) -> str:
    """
    DEPRECATED: Phone-only identification. room_name is ignored.
    """
    return await identify_customer_from_room(phone)


async def load_org_config(org_id: str) -> Dict[str, Any]:
    """
    Load complete organization configuration from backend API.
    
    This loads configuration from multiple endpoints:
    - GET /api/v1/organizations/me: Organization details (name, address, contact, opening hours, etc.)
    - GET /api/v1/receptionist: AI receptionist configuration (agent name, voice, greeting, etc.)
    
    Note: Backend requires JWT authentication. The BACKEND_API_TOKEN should be a valid JWT token
    for a service account or internal API key support should be added to the backend.
    
    Args:
        org_id: Organization identifier (e.g., 'westbury')
    
    Returns:
        Dictionary with complete organization configuration
    
    Raises:
        ValueError: If org_id is invalid or organization not found
        ConnectionError: If network error occurs after retries
        Exception: If configuration cannot be loaded
    """
    if not org_id or not org_id.strip():
        raise ValueError("org_id cannot be empty")
    
    timeout = aiohttp.ClientTimeout(total=API_TIMEOUT)
    
    # Use the internal config endpoint
    # This single endpoint returns both organization and AI receptionist config
    config_url = f"{BACKEND_API}/internal/{org_id}/config"
    
    # Internal endpoints require X-Internal-API-Key header for service-to-service auth
    internal_headers = {}
    if INTERNAL_API_KEY:
        internal_headers["X-Internal-API-Key"] = INTERNAL_API_KEY
    
    config = {}
    last_exception = None
    
    # Retry logic with exponential backoff
    for attempt in range(API_RETRY_MAX_ATTEMPTS):
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                # Get complete configuration from internal endpoint (single call)
                async with session.get(config_url, headers=internal_headers) as org_response:
                    if org_response.status == 200:
                        config_data = await org_response.json()
                        # Internal config endpoint returns: {org_id, org_slug, name, phone, timezone, opening_hours, ai_receptionist}
                        
                        # Store organization details
                        config["org_id"] = config_data.get("org_id", org_id)
                        config["organization_id"] = org_id
                        config["org_slug"] = config_data.get("org_slug", org_id)
                        config["name"] = config_data.get("name", "Unknown Practice")
                        config["phone"] = config_data.get("phone")
                        config["timezone"] = config_data.get("timezone", "Europe/London")
                        config["opening_hours"] = config_data.get("opening_hours", {})
                        
                        logger.info(f"✓ Loaded organization details for: {org_id} ({config.get('name', 'Unknown')})")
                        
                        # Store AI receptionist config
                        ai_data = config_data.get("ai_receptionist", {})
                        config["ai_receptionist"] = ai_data
                        config["agent_name"] = ai_data.get("agent_name", "Sophia")
                        config["voice"] = ai_data.get("voice", "alloy")
                        config["default_greeting"] = ai_data.get("greeting", "")
                        config["bookable_services"] = ai_data.get("bookable_services", [])
                        config["call_handling"] = ai_data.get("call_handling", {})
                        config["system_prompt"] = ""  # Not provided by internal endpoint yet
                        
                        logger.info(f"✓ Loaded AI receptionist config: agent={config['agent_name']}, voice={config['voice']}")
                    elif org_response.status == 404:
                        logger.error(f"Organization '{org_id}' not found in backend (404)")
                        raise ValueError(f"Organization '{org_id}' not found")
                    else:
                        error_text = await org_response.text()
                        logger.warning(f"Failed to load configuration: {org_response.status} - {error_text} (attempt {attempt + 1}/{API_RETRY_MAX_ATTEMPTS})")
                        if attempt < API_RETRY_MAX_ATTEMPTS - 1:
                            delay = API_RETRY_INITIAL_DELAY * (2 ** attempt)
                            await asyncio.sleep(delay)
                        else:
                            raise Exception(f"Failed to load configuration after {API_RETRY_MAX_ATTEMPTS} attempts: {org_response.status}")
                
                # If we got here, we have at least organization config
                if config:
                    logger.info(f"Successfully loaded configuration for organization: {org_id}")
                    return config
                else:
                    raise Exception("No configuration data received")
        
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            last_exception = e
            logger.warning(f"Network error loading org config (attempt {attempt + 1}/{API_RETRY_MAX_ATTEMPTS}): {e}")
            if attempt < API_RETRY_MAX_ATTEMPTS - 1:
                delay = API_RETRY_INITIAL_DELAY * (2 ** attempt)
                await asyncio.sleep(delay)
            else:
                logger.error(f"Failed to load org config after {API_RETRY_MAX_ATTEMPTS} attempts: {last_exception}")
                raise ConnectionError(f"Network error loading org config after {API_RETRY_MAX_ATTEMPTS} attempts: {last_exception}")
        
        except (ValueError, Exception) as e:
            # Don't retry for client errors (404, validation errors, etc.)
            raise
    
    # Should never reach here, but just in case
    raise Exception(f"Failed to load org config for {org_id} after {API_RETRY_MAX_ATTEMPTS} attempts")


async def get_system_prompt_from_api(org_id: str) -> str:
    """
    Get system prompt for an organization from the backend API.
    
    Uses GET /api/v1/receptionist endpoint.
    
    Args:
        org_id: Organization identifier
    
    Returns:
        System prompt string (empty string if not found or error occurs)
    """
    if not org_id or not org_id.strip():
        logger.error("org_id cannot be empty")
        return ""
    
    timeout = aiohttp.ClientTimeout(total=API_TIMEOUT)
    
    # Use internal config endpoint instead
    url = f"{BACKEND_API}/internal/{org_id}/config"
    
    headers = {}
    if INTERNAL_API_KEY:
        headers["X-Internal-API-Key"] = INTERNAL_API_KEY
    last_exception = None
    
    # Retry logic with exponential backoff
    for attempt in range(API_RETRY_MAX_ATTEMPTS):
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(url, headers=headers) as response:
                    if response.status == 200:
                        data = await response.json()
                        prompt = data.get("system_prompt", "")
                        if prompt:
                            logger.info(f"Retrieved system prompt for {org_id}")
                        return prompt
                    else:
                        logger.warning(f"Failed to get system prompt: {response.status} (attempt {attempt + 1}/{API_RETRY_MAX_ATTEMPTS})")
                        if attempt < API_RETRY_MAX_ATTEMPTS - 1:
                            delay = API_RETRY_INITIAL_DELAY * (2 ** attempt)
                            await asyncio.sleep(delay)
                        else:
                            return ""
        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            last_exception = e
            logger.warning(f"Network error getting system prompt (attempt {attempt + 1}/{API_RETRY_MAX_ATTEMPTS}): {e}")
            if attempt < API_RETRY_MAX_ATTEMPTS - 1:
                delay = API_RETRY_INITIAL_DELAY * (2 ** attempt)
                await asyncio.sleep(delay)
            else:
                logger.error(f"Failed to get system prompt after {API_RETRY_MAX_ATTEMPTS} attempts: {last_exception}")
                return ""
        except Exception as e:
            logger.error(f"Unexpected error getting system prompt for {org_id}: {e}")
            return ""
    
    return ""


def get_recording_url(org_config: Dict[str, Any], room_name: str) -> str:
    """
    Generate organization-specific recording URL.
    
    Args:
        org_config: Organization configuration dict with azure_storage info
        room_name: LiveKit room name
    
    Returns:
        Full URL to the recording file
    
    Raises:
        ValueError: If org_id cannot be determined from config
    """
    azure_config = org_config.get("azure_storage", {})
    container = azure_config.get("container", DEFAULT_AZURE_CONTAINER)
    # Get organization ID from config - must be present for multi-tenant
    org_id = org_config.get("org_id") or org_config.get("organization_id")
    if not org_id:
        raise ValueError(
            "Cannot generate recording URL: org_id not found in organization config. "
            "This indicates a configuration error."
        )
    folder = azure_config.get("folder", org_id)
    
    return f"{DEFAULT_AZURE_BASE_URL}/{container}/{folder}/{room_name}.ogg"


def get_consultation_service_mapping(org_config: Dict[str, Any]) -> Dict[str, str]:
    """
    Get consultation type to service ID mapping for an organization.
    
    Args:
        org_config: Organization configuration dict
    
    Returns:
        Dictionary mapping consultation_type -> service_id
    """
    return org_config.get("consultation_types", {})


def get_service_id_mappings(org_config: Dict[str, Any]) -> Dict[str, str]:
    """
    Get old to new service ID mappings for an organization.
    
    Args:
        org_config: Organization configuration dict
    
    Returns:
        Dictionary mapping old_service_id -> new_service_id
    """
    return org_config.get("service_id_mappings", {})


def get_doctors_by_consultation(
    org_config: Dict[str, Any],
    consultation_type: str
) -> list:
    """
    Get list of doctors available for a specific consultation type.
    
    Args:
        org_config: Organization configuration dict
        consultation_type: Type of consultation (e.g., 'general_consultation')
    
    Returns:
        List of doctor dictionaries with 'name' and 'id' keys
    """
    doctors = org_config.get("doctors", {})
    return doctors.get(consultation_type, [])


def get_all_doctor_ids(org_config: Dict[str, Any]) -> list:
    """
    Get all unique doctor IDs for an organization.
    
    Args:
        org_config: Organization configuration dict
    
    Returns:
        List of unique doctor ID strings
    """
    doctors = org_config.get("doctors", {})
    all_ids = set()
    
    for consultation_doctors in doctors.values():
        for doctor in consultation_doctors:
            if isinstance(doctor, dict) and "id" in doctor:
                all_ids.add(doctor["id"])
    
    return list(all_ids)


def get_organization_name(org_config: Dict[str, Any]) -> str:
    """
    Get organization/practice name.
    
    Args:
        org_config: Organization configuration dict
    
    Returns:
        Organization name string
    """
    # Get organization name from config
    org = org_config.get("organization", {})
    if isinstance(org, dict):
        return org.get("name", "Dental Practice")
    return org_config.get("name", "Dental Practice")


def get_organization_address(org_config: Dict[str, Any]) -> str:
    """
    Get formatted organization address.
    
    Args:
        org_config: Organization configuration dict
    
    Returns:
        Formatted address string
    """
    # Get address from organization config
    org = org_config.get("organization", {})
    if isinstance(org, dict):
        address = org.get("address", {})
    else:
        address = org_config.get("address", {})
    
    parts = [
        address.get("street", ""),
        address.get("city", ""),
        address.get("postcode", ""),
    ]
    
    return "\n".join(filter(None, parts))


def get_agent_name(org_config: Dict[str, Any]) -> str:
    """
    Get AI agent name for the organization.
    
    Args:
        org_config: Organization configuration dict
    
    Returns:
        Agent name string (default: "Emma")
    """
    # Check in ai_receptionist config first, then top level
    ai_config = org_config.get("ai_receptionist", {})
    if isinstance(ai_config, dict):
        agent_name = ai_config.get("agent_name")
        if agent_name:
            return agent_name
    return org_config.get("agent_name", "Emma")


class OrganizationContext:
    """
    Class to hold and manage organization context throughout a call.
    
    This class provides easy access to all organization-specific configuration
    and can be passed to function tools.
    
    """
    
    def __init__(self, org_id: str, config: Dict[str, Any]):
        """
        Initialize organization context.
        
        Args:
            org_id: Organization identifier
            config: Full organization configuration from load_org_config()
        """
        self.org_id = org_id
        self.organization_id = org_id
        self.config = config
        self._consultation_mapping = None
    
    @property
    def name(self) -> str:
        """Get organization/practice name."""
        return get_organization_name(self.config)
    
    @property
    def address(self) -> str:
        """Get formatted organization address."""
        return get_organization_address(self.config)
    
    @property
    def agent_name(self) -> str:
        """Get AI agent name."""
        return get_agent_name(self.config)
    
    @property
    def system_prompt(self) -> str:
        """Get system prompt."""
        return self.config.get("system_prompt", "")
    
    @property
    def consultation_types(self) -> Dict[str, str]:
        """Get consultation type to service ID mapping."""
        return get_consultation_service_mapping(self.config)
    
    @property
    def service_id_mappings(self) -> Dict[str, str]:
        """Get old to new service ID mappings."""
        return get_service_id_mappings(self.config)
    
    def get_recording_url(self, room_name: str) -> str:
        """Generate recording URL for this organization."""
        return get_recording_url(self.config, room_name)
    
    def get_doctors_for_consultation(self, consultation_type: str) -> list:
        """Get doctors available for a consultation type."""
        return get_doctors_by_consultation(self.config, consultation_type)
    
    def get_all_doctor_ids(self) -> list:
        """Get all unique doctor IDs."""
        return get_all_doctor_ids(self.config)
    
    def get_api_headers(self) -> Dict[str, str]:
        """Get headers for internal API requests."""
        headers = {}
        if INTERNAL_API_KEY:
            headers["X-Internal-API-Key"] = INTERNAL_API_KEY
        return headers
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert context to dictionary for logging/debugging."""
        return {
            "org_id": self.org_id,
            "organization_id": self.organization_id,
            "name": self.name,
            "agent_name": self.agent_name,
            "consultation_types": self.consultation_types,
        }


async def create_organization_context(room_name: str, phone: Optional[str] = None) -> OrganizationContext:
    """
    Factory function to create an OrganizationContext instance.
    
    This handles the full flow of identifying the organization and loading their config.
    
    Args:
        room_name: LiveKit room name (ignored; kept for compatibility)
        phone: Optional phone number from SIP (required for phone-only identification)
    
    Returns:
        Initialized OrganizationContext instance
    """
    org_id = await identify_customer_from_room(phone)
    config = await load_org_config(org_id)
    return OrganizationContext(org_id, config)


async def identify_customer_from_phone(phone: Optional[str]) -> Optional[str]:
    """
    Identify organization from an inbound phone number using an internal backend lookup.

    Returns org_slug (string) if found, or None on failure/not-found.
    """
    if not phone:
        return None

    lookup_url = f"{BACKEND_API}/internal/lookup/phone"
    headers = {}
    if INTERNAL_API_KEY:
        headers["X-Internal-API-Key"] = INTERNAL_API_KEY

    timeout = aiohttp.ClientTimeout(total=API_TIMEOUT)
    last_exception = None

    # Retry with exponential backoff for transient errors
    for attempt in range(API_RETRY_MAX_ATTEMPTS):
        try:
            async with aiohttp.ClientSession(timeout=timeout) as session:
                async with session.get(lookup_url, headers=headers, params={"phone": phone}) as resp:
                    if resp.status == 200:
                        data = await resp.json()
                        # Expecting {"org_slug": "<slug>"} or similar
                        org_slug = data.get("org_slug") or data.get("org_id") or data.get("organization")
                        if org_slug:
                            masked = hashlib.sha256(phone.encode()).hexdigest()[:8]
                            logger.info(f"Identified org from phone (masked): {masked} -> {org_slug}")
                            return org_slug
                        return None
                    elif resp.status == 404:
                        return None
                    else:
                        # retry on 5xx
                        text = await resp.text()
                        logger.warning(f"Phone lookup returned {resp.status}: {text} (attempt {attempt + 1})")
                        if attempt < API_RETRY_MAX_ATTEMPTS - 1:
                            await asyncio.sleep(API_RETRY_INITIAL_DELAY * (2 ** attempt))
                        else:
                            return None

        except (aiohttp.ClientError, asyncio.TimeoutError) as e:
            last_exception = e
            if attempt < API_RETRY_MAX_ATTEMPTS - 1:
                await asyncio.sleep(API_RETRY_INITIAL_DELAY * (2 ** attempt))
                continue
            logger.warning(f"Phone lookup network error: {type(e).__name__}")
            return None


async def identify_customer_from_room(phone: Optional[str]) -> str:
    """
    Identify organization/customer using phone-only identification.

    This wrapper is kept for compatibility with `AgentFactory`. It will
    attempt to resolve the org via `identify_customer_from_phone()` and
    will raise a ValueError if the phone lookup does not return an org.

    Returns org_id (string) or raises ValueError when identification fails.
    """
    # Enforce phone-only identification
    if not phone:
        raise ValueError("Phone number required for organization identification")

    org = await identify_customer_from_phone(phone)
    if org:
        return org

    masked = hashlib.sha256((phone or "").encode()).hexdigest()[:8]
    error_msg = (
        f"Unable to identify organization from phone (masked: {masked}). "
        f"Ensure inbound phone mapping exists in backend for this number."
    )
    logger.error(error_msg)
    raise ValueError(error_msg)


class CustomerContext(OrganizationContext):
    """Compatibility wrapper used by existing agent code.

    Accepts the same constructor args as OrganizationContext; provides
    the same properties (`org_id`, `config`, etc.).
    """
    def __init__(self, org_id: str, config: Dict[str, Any]):
        super().__init__(org_id, config)


# ============= Alias Functions for Backward Compatibility =============

async def load_customer_config(customer_id: str) -> Dict[str, Any]:
    """
    Alias for load_org_config().
    
    Maintains compatibility with agent_factory.py which uses 'customer_id' terminology.
    In this system, customer_id and org_id are the same thing.
    
    Args:
        customer_id: Organization identifier (same as org_id)
    
    Returns:
        Organization configuration dictionary
    """
    return await load_org_config(customer_id)
