"""Identity management - binding fingerprint + proxy + cookies into consistent identities."""

from __future__ import annotations
import json
import uuid
from datetime import datetime
from typing import Optional
from pathlib import Path

from core.models import ScrapingIdentity, FingerprintIdentity
from stealth.fingerprint import FingerprintGenerator
from core.config import get_settings


class IdentityManager:
    """Manages scraping identities: create, store, retrieve, retire."""

    def __init__(self):
        self.settings = get_settings()
        self.identities: dict[str, ScrapingIdentity] = {}
        self._pool: list[str] = []  # Available identity IDs
        self._used: set[str] = set()  # Currently in-use identity IDs
        self._storage_path = Path(self.settings.storage_dir) / "identities.json"
        self._load()

    def _load(self):
        """Load persisted identities from disk."""
        if self._storage_path.exists():
            try:
                data = json.loads(self._storage_path.read_text())
                for id_data in data.get("identities", []):
                    identity = ScrapingIdentity(**id_data)
                    self.identities[identity.id] = identity
                    if identity.id not in self._used:
                        self._pool.append(identity.id)
            except Exception:
                pass

    def _save(self):
        """Persist identities to disk."""
        self._storage_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "identities": [id_model.model_dump(mode="json") for id_model in self.identities.values()]
        }
        self._storage_path.write_text(json.dumps(data, default=str, indent=2))

    def create_identity(
        self,
        proxy_url: Optional[str] = None,
        seed: Optional[int] = None,
        target_url: Optional[str] = None,
        chameleon: bool = False,
    ) -> ScrapingIdentity:
        """Create a new scraping identity with bound fingerprint + proxy."""
        identity_id = str(uuid.uuid4())[:8]

        # Generate fingerprint
        if chameleon and target_url:
            fingerprint = FingerprintGenerator.generate_chameleon(target_url)
        elif proxy_url:
            fingerprint = FingerprintGenerator.generate_from_proxy(proxy_url)
        elif seed:
            fingerprint = FingerprintGenerator.generate(seed=seed)
        else:
            fingerprint = FingerprintGenerator.generate()

        # Parse proxy URL
        proxy_server = ""
        proxy_username = ""
        proxy_password = ""
        if proxy_url:
            # Parse http://user:pass@host:port
            try:
                from urllib.parse import urlparse
                parsed = urlparse(proxy_url)
                proxy_server = f"{parsed.scheme}://{parsed.hostname}:{parsed.port or 80}"
                proxy_username = parsed.username or ""
                proxy_password = parsed.password or ""
            except Exception:
                proxy_server = proxy_url

        identity = ScrapingIdentity(
            id=identity_id,
            fingerprint=fingerprint,
            proxy_url=proxy_url or "",
            proxy_server=proxy_server,
            proxy_username=proxy_username,
            proxy_password=proxy_password,
        )

        self.identities[identity_id] = identity
        self._pool.append(identity_id)
        self._save()
        return identity

    def acquire_identity(self, target_url: Optional[str] = None) -> ScrapingIdentity:
        """Acquire an identity from the pool or create a new one."""
        # Try to get an available identity from pool
        while self._pool:
            identity_id = self._pool.pop(0)
            if identity_id in self.identities and identity_id not in self._used:
                self._used.add(identity_id)
                identity = self.identities[identity_id]
                identity.last_used = datetime.utcnow()
                return identity

        # Create new identity
        identity = self.create_identity(
            target_url=target_url,
            chameleon=True if target_url else False,
        )
        self._used.add(identity.id)
        return identity

    def release_identity(self, identity_id: str, success: bool = True):
        """Release an identity back to the pool after use."""
        if identity_id in self._used:
            self._used.discard(identity_id)

        if identity_id in self.identities:
            identity = self.identities[identity_id]
            if success:
                identity.success_count += 1
            else:
                identity.block_count += 1
            identity.last_used = datetime.utcnow()

            # Retire identities with too many blocks
            if identity.block_count > 5 and identity.block_count > identity.success_count:
                # Don't return to pool
                pass
            else:
                self._pool.append(identity_id)

        self._save()

    def retire_identity(self, identity_id: str):
        """Permanently remove an identity from circulation."""
        self._used.discard(identity_id)
        if identity_id in self._pool:
            self._pool.remove(identity_id)
        self._save()

    def get_identity(self, identity_id: str) -> Optional[ScrapingIdentity]:
        """Get a specific identity by ID."""
        return self.identities.get(identity_id)

    def list_identities(self) -> list[ScrapingIdentity]:
        """List all identities."""
        return list(self.identities.values())

    def update_cookies(self, identity_id: str, cookies: list[dict]):
        """Update the cookies for an identity."""
        if identity_id in self.identities:
            self.identities[identity_id].cookies = cookies
            self._save()

    @property
    def pool_size(self) -> int:
        return len(self._pool)

    @property
    def active_count(self) -> int:
        return len(self._used)
