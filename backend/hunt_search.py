"""Public professional-profile discovery. Provider snippets are not candidate evidence."""
import json
import os
import re
import time
import unicodedata
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from typing import Literal


class HuntSearchInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    job_title: str = Field(default="", max_length=120)
    location: str = Field(default="", max_length=120)
    target_companies: str = Field(default="", max_length=160)
    keywords: str = Field(default="", max_length=160)
    relevant_experience: str = Field(default="", max_length=120)
    limit: Literal[10, 25, 50, 100] = 10

    @field_validator("job_title", "location", "target_companies", "keywords", "relevant_experience", mode="before")
    @classmethod
    def clean_terms(cls, value):
        if not isinstance(value, str):
            raise ValueError("Search filters must be text.")
        value = " ".join(value.split())
        if (value and not any(c.isalnum() for c in value)) or any(not (c.isalnum() or c in " +#.,-&/()") for c in value):
            raise ValueError("Use job-related words and ordinary punctuation only.")
        return value

    @field_validator("limit", mode="before")
    @classmethod
    def strict_limit(cls, value):
        if type(value) is not int:
            raise ValueError("Invalid result limit.")
        return value

    @model_validator(mode="after")
    def has_filter(self):
        if not any((self.job_title, self.location, self.target_companies, self.keywords, self.relevant_experience)):
            raise ValueError("Enter at least one job-related filter.")
        return self


class HuntProviderError(Exception):
    pass


def valid_source_title(value):
    return (isinstance(value, str) and bool(value.strip()) and value == value.strip()
            and len(value) <= 200 and "@" not in value
            and not any(unicodedata.category(c) in ("Cc", "Cf") for c in value))


def normalize_profile_url(value):
    if not isinstance(value, str) or len(value) > 2048:
        return None
    try:
        parsed = urlsplit(value)
        if (parsed.scheme != "https" or parsed.hostname not in ("linkedin.com", "www.linkedin.com")
                or parsed.username or parsed.password or parsed.port is not None):
            return None
    except ValueError:
        return None
    match = re.fullmatch(r"/in/([A-Za-z0-9][A-Za-z0-9_-]{0,99})/?", parsed.path)
    if not match:
        return None
    return "https://www.linkedin.com/in/" + match.group(1).lower() + "/"


def search_profiles(filters: HuntSearchInput):
    api_key = os.getenv("SERPER_API_KEY", "").strip()
    if os.getenv("HUNT_SEARCH_PROVIDER", "").strip().lower() != "serper" or not api_key:
        raise HuntProviderError("Search provider is unavailable.")
    terms = [filters.job_title, filters.location, filters.keywords, filters.relevant_experience]
    companies = [term.strip() for term in filters.target_companies.split(",") if term.strip()]
    query_parts = ['"' + term + '"' for term in terms if term]
    if companies:
        query_parts.append("(" + " OR ".join('"' + company + '"' for company in companies) + ")")
    query = "site:linkedin.com/in/ " + " ".join(query_parts)
    deadline = time.monotonic() + 20
    try:
        with httpx.Client(timeout=5, follow_redirects=False) as client:
            with client.stream("POST", "https://google.serper.dev/search", headers={"X-API-KEY": api_key},
                               json={"q": query, "num": filters.limit}) as response:
                if time.monotonic() > deadline:
                    raise HuntProviderError("Search provider timed out.")
                if response.status_code != 200:
                    raise HuntProviderError("Search provider is unavailable.")
                chunks = bytearray()
                for chunk in response.iter_bytes():
                    if time.monotonic() > deadline:
                        raise HuntProviderError("Search provider timed out.")
                    if len(chunks) + len(chunk) > 1024 * 1024:
                        raise HuntProviderError("Invalid search provider response.")
                    chunks.extend(chunk)
        payload = json.loads(chunks)
    except (httpx.HTTPError, ValueError, UnicodeDecodeError) as exc:
        raise HuntProviderError("Search provider is unavailable.") from exc
    if not isinstance(payload, dict) or payload.get("error") or not isinstance(payload.get("organic"), list):
        raise HuntProviderError("Invalid search provider response.")
    results, seen = [], set()
    for item in payload.get("organic", [])[:100]:
        if not isinstance(item, dict):
            continue
        url = normalize_profile_url(item.get("link"))
        title = item.get("title")
        if not url or url in seen or not isinstance(title, str):
            continue
        if any(unicodedata.category(c) in ("Cc", "Cf") for c in title):
            continue
        title = " ".join(title.split())[:200]
        if not valid_source_title(title):
            continue
        seen.add(url)
        results.append({"source_url": url, "source_title": title, "source_provider": "serper"})
        if len(results) == filters.limit:
            break
    return results
