"""Transport the identity of a decision and a digest of the original display."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import struct
from dataclasses import asdict, dataclass, field, replace

from engine.storage.generation import BARE_LIMIT
from engine.table.records import NUMBER, About, Confirmation, Offer, Version

# For distinct prompts with identical terms in the same second, include a
# discriminator from the originating request. Use the spare high target bit
# for the number flag. Base85 leaves room for both action codes.
_PROMPT = struct.Struct(">QQQIqI")
_CHOSEN = 1 << 63
_DIGEST = 12


def fingerprint(parts: Confirmation) -> bytes:
    terms = asdict(parts)
    choice = parts.action.choice
    if choice is None or (choice.key == NUMBER.key and choice.value == parts.action.number):
        del terms["action"]["choice"]  # already bound by number on existing confirmations
    encoded = json.dumps(terms, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode()).digest()[:_DIGEST]


@dataclass(frozen=True)
class OfferButton:
    """Keep the original terms comparable without keeping the offer in memory."""
    about: About
    version: int
    key: str
    digest: str

    @classmethod
    def shown(cls, about: About, offer: Offer, *, bind_revision=False) -> OfferButton:
        version, = (v.version for v in offer.reads if (v.kind, v.id) == (about.kind, about.id))
        terms = asdict(offer)
        terms.pop("unavailable")
        del terms["wider"]
        if offer.subjects is None:
            del terms["subjects"]  # original address format
        else:
            del terms["label"]
        # Appearance is not a term. A form or menu is, including the choices it opens.
        for key in ("style", "emoji", "row", "show_unavailable"):
            del terms[key]
        if offer.opens is None:
            del terms["opens"]
        # Keep live buttons byte-for-byte. New declarations bind the key, type and full set of values.
        if offer.choice in (None, NUMBER):
            del terms["choice"]
            terms["number"] = offer.choice is not None
        if terms["sheet"] is None:
            del terms["sheet"]
        # A named follow-up is bound to the record as it was shown: a change to it redraws, never applies.
        if offer.immediate and not bind_revision and offer.sheet is None:
            # Keep the sheet identity. The writer checks and records its live revision.
            for read in terms["reads"]:
                if read["kind"] == "sheet":
                    del read["version"]
        data = json.dumps([asdict(about), terms], sort_keys=True, separators=(",", ":"), allow_nan=False)
        digest = base64.urlsafe_b64encode(hashlib.sha256(data.encode()).digest()[:_DIGEST]).decode()
        return cls(about, version, offer.key, digest)

    def matches(self, about: About, offer: Offer) -> bool:
        if self == self.shown(about, offer):
            return True
        if any(self == self.shown(about, replace(offer, subjects=keys))
               for keys in offer.wider if offer.subjects and set(offer.subjects) < set(keys)):
            return True
        # Changing who else can act must not invalidate the holder's own unchanged quote.
        # The runner checks today's audience and journal permissions independently.
        if offer.may in ("named", "named_or_gm"):
            previous = "named" if offer.may == "named_or_gm" else "named_or_gm"
            if self == self.shown(about, replace(offer, may=previous)):
                return True
        # Already posted buttons can still match their original, fully bound quote.
        return (offer.immediate and any(v.kind == "sheet" for v in offer.reads)
                and self == self.shown(about, offer, bind_revision=True))

    @property
    def target(self) -> Version:
        return Version(self.about.kind, self.about.id, self.version)

    def encode(self) -> str:
        if (self.about.kind not in ("test", "contest")
                or any(type(n) is not int or not 0 < n < _CHOSEN for n in (self.about.id, self.version))
                or not re.fullmatch(r"[a-zA-Z0-9_-]{1,20}", self.key)
                or not re.fullmatch(r"[a-zA-Z0-9_-]{16}", self.digest)):
            raise ValueError("Invalid offer button")
        return f"{self.about.kind}:{self.about.id}:{self.version}:{self.key}:{self.digest}"

    @classmethod
    def decode(cls, value: str) -> OfferButton:
        if len(value) > 85:
            raise ValueError("Oversized offer button")
        kind, number, version, key, digest = value.split(":")
        button = cls(About(kind, int(number)), int(version), key, digest)
        if button.encode() != value:
            raise ValueError("Invalid offer button")
        return button


@dataclass(frozen=True)
class Button:
    kind: str
    target: int | None
    offer: str
    number: int | None
    actor: str
    channel: str
    until: int
    digest: bytes
    prompt: int
    # A screen binds the stored question on dispatch. Trusted callers use the plain button.
    screen: str | None = field(default=None, compare=False, repr=False)

    @classmethod
    def shown(cls, parts: Confirmation) -> Button:
        action = parts.action
        target = action.contest if isinstance(action.contest, int) else action.test or action.character
        # Campaign actions use dotted journal kinds. The button grammar permits a single word.
        kind = "join" if action.kind == "campaign.join" else action.kind
        return cls(kind, target, action.offer, action.number,
                   parts.actor, parts.channel, parts.until, fingerprint(parts), parts.prompt)

    def encode(self) -> str:
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", self.kind) or not re.fullmatch(r"[a-zA-Z0-9_-]*", self.offer):
            raise ValueError("Invalid action code")
        if not 0 < self.prompt < 2**32:
            raise ValueError("Invalid prompt number")
        if self.target is not None and not 0 < self.target < _CHOSEN:
            raise ValueError("Invalid confirmation target")
        target = (self.target or 0) | (_CHOSEN if self.number is not None else 0)
        data = _PROMPT.pack(int(self.actor), int(self.channel), target, self.until, self.number or 0, self.prompt)
        payload = base64.b85encode(data + self.digest).decode()
        value = f"c:{self.kind}:{self.offer}:{payload}"
        if len(value) > BARE_LIMIT:
            raise ValueError("Action codes exceed the button limit")
        return value

    @classmethod
    def decode(cls, value: str) -> Button:
        if len(value) > BARE_LIMIT:
            raise ValueError("Oversized confirmation")
        _, kind, offer, payload = value.split(":")
        data = base64.b85decode(payload)
        if len(data) != _PROMPT.size + _DIGEST:
            raise ValueError("Invalid confirmation length")
        actor, channel, target, until, number, prompt = _PROMPT.unpack_from(data)
        chosen = target & _CHOSEN
        target &= _CHOSEN - 1
        button = cls(kind, target or None, offer, number if chosen else None,
                     str(actor), str(channel), until, data[-_DIGEST:], prompt)
        if button.encode() != value:
            raise ValueError("Invalid confirmation")
        return button
