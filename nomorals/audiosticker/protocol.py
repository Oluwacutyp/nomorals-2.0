"""Pure-Python protobuf wire codec for WhatsApp audio-sticker messages.

PROVENANCE / VERIFICATION STATUS
--------------------------------
The feature idea and the two headline field numbers come from a third-party
snippet (credit: Rabbit).  That snippet is *not* Stephanie's code and none of
its protocol claims have been verified against a live WhatsApp client, a
captured stanza, or an authoritative ``.proto`` in this repository.  Every
constant below therefore carries an explicit provenance label:

* ``CLAIMED_UNVERIFIED`` -- asserted by the snippet; arithmetic checked here
  (tag == field<<3 | wire_type) but wire semantics NOT proven.
* ``ASSUMED_UNVERIFIED`` -- our structural guess needed to encode anything at
  all (e.g. inner field numbers of ``AudioStickerMessage``).
* ``WIRE_FORMAT`` -- generic protobuf wire-format facts (varint, tags), which
  are standard and not WhatsApp-specific.

Do not ship traffic built on the unverified constants until the verification
plan in ``git history`` has been run against a real client.
The codec is deliberately generic (unknown fields round-trip byte-exactly) so
that correcting a field number later is a constant change, not a rewrite.
No monkeypatching of any generated proto module is done or needed: this is a
clean, standalone extension point (see ``ProtoExtensionPlan``).
"""
from __future__ import annotations

from dataclasses import dataclass
from dataclasses import field as dc_field
from enum import Enum
from typing import Iterable


class Provenance(Enum):
    CLAIMED_UNVERIFIED = "claimed-by-third-party-snippet-unverified"
    ASSUMED_UNVERIFIED = "assumed-by-nomorals-unverified"
    WIRE_FORMAT = "protobuf-wire-format-standard"


@dataclass(frozen=True)
class FieldClaim:
    name: str
    number: int
    wire_type: int
    provenance: Provenance
    note: str = ""

    @property
    def tag(self) -> int:
        return (self.number << 3) | self.wire_type


WIRE_VARINT = 0
WIRE_64BIT = 1
WIRE_LENGTH = 2
WIRE_32BIT = 5

# --- Headline claims from the snippet (credit: Rabbit) -----------------------
# Claim A: "stickerMessage is field 26" -> tag 26<<3|2 = 210.  Arithmetic
# checks out.  (This also matches the long-standing Baileys Message layout
# where stickerMessage=26, but that is corroboration from memory, not proof
# captured in this repo -- still labelled unverified.)
MESSAGE_STICKER_FIELD = FieldClaim(
    "Message.stickerMessage", 26, WIRE_LENGTH, Provenance.CLAIMED_UNVERIFIED,
    "snippet claim; tag 210")
# Claim B: "FutureProofMessage.audioStickerMessage is field 134" ->
# tag 134<<3|2 = 1074.  Arithmetic checks out; semantics unproven.  Note the
# open question recorded in the doc: some layouts put audioStickerMessage on
# Message itself, others nest it in FutureProofMessage.  Both encoders are
# provided; neither is asserted correct.
FUTURE_PROOF_AUDIO_STICKER_FIELD = FieldClaim(
    "FutureProofMessage.audioStickerMessage", 134, WIRE_LENGTH,
    Provenance.CLAIMED_UNVERIFIED, "snippet claim; tag 1074")
MESSAGE_AUDIO_STICKER_FIELD = FieldClaim(
    "Message.audioStickerMessage", 134, WIRE_LENGTH,
    Provenance.ASSUMED_UNVERIFIED,
    "alternative placement of the same claimed number, for A/B verification")
MESSAGE_AUDIO_FIELD = FieldClaim(
    "Message.audioMessage", 8, WIRE_LENGTH, Provenance.ASSUMED_UNVERIFIED,
    "conventional Baileys layout; not in the snippet, not verified here")

# Inner AudioStickerMessage layout: pure assumption, needed to encode.
AUDIO_STICKER_STICKER_FIELD = FieldClaim(
    "AudioStickerMessage.stickerMessage", 1, WIRE_LENGTH,
    Provenance.ASSUMED_UNVERIFIED)
AUDIO_STICKER_AUDIO_FIELD = FieldClaim(
    "AudioStickerMessage.audioMessage", 2, WIRE_LENGTH,
    Provenance.ASSUMED_UNVERIFIED)

ALL_CLAIMS = (
    MESSAGE_STICKER_FIELD, FUTURE_PROOF_AUDIO_STICKER_FIELD,
    MESSAGE_AUDIO_STICKER_FIELD, MESSAGE_AUDIO_FIELD,
    AUDIO_STICKER_STICKER_FIELD, AUDIO_STICKER_AUDIO_FIELD,
)


class WireError(ValueError):
    pass


# --- Generic wire primitives --------------------------------------------------

def encode_varint(value: int) -> bytes:
    if isinstance(value, bool) or not isinstance(value, int):
        raise WireError("varint value must be an integer")
    if value < 0:
        value &= (1 << 64) - 1  # proto int64 two's-complement form
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def decode_varint(data: bytes, pos: int = 0) -> tuple[int, int]:
    if not isinstance(data, (bytes, bytearray)):
        raise WireError("wire data must be bytes")
    if isinstance(pos, bool) or not isinstance(pos, int) or pos < 0:
        raise WireError("wire offset is not valid")
    data = bytes(data)
    result = shift = 0
    while True:
        if pos >= len(data):
            raise WireError("truncated varint")
        b = data[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift >= 70:
            raise WireError("varint too long")


def encode_tag(field_number: int, wire_type: int) -> bytes:
    if isinstance(field_number, bool) \
            or not isinstance(field_number, int) or field_number <= 0:
        raise WireError("field number must be positive")
    if wire_type not in (WIRE_VARINT, WIRE_64BIT, WIRE_LENGTH, WIRE_32BIT):
        raise WireError("wire type is not valid")
    return encode_varint((field_number << 3) | wire_type)


def encode_length_field(field_number: int, payload: bytes) -> bytes:
    if not isinstance(payload, (bytes, bytearray)):
        raise WireError("length field payload must be bytes")
    payload = bytes(payload)
    return encode_tag(field_number, WIRE_LENGTH) + encode_varint(len(payload)) + payload


def encode_varint_field(field_number: int, value: int) -> bytes:
    return encode_tag(field_number, WIRE_VARINT) + encode_varint(value)


def encode_string_field(field_number: int, text: str) -> bytes:
    if not isinstance(text, str):
        raise WireError("string field value must be a string")
    return encode_length_field(field_number, text.encode("utf-8"))


@dataclass(frozen=True)
class RawField:
    number: int
    wire_type: int
    value: int | bytes  # int for varint, bytes otherwise (payload, no tag/len)

    def encode(self) -> bytes:
        if self.wire_type == WIRE_VARINT:
            return encode_varint_field(self.number, int(self.value))
        return encode_tag(self.number, self.wire_type) + (
            encode_varint(len(self.value)) + self.value
            if self.wire_type == WIRE_LENGTH else self.value)


def decode_fields(data: bytes) -> list[RawField]:
    if not isinstance(data, (bytes, bytearray)):
        raise WireError("wire data must be bytes")
    data = bytes(data)
    fields, pos = [], 0
    while pos < len(data):
        tag, pos = decode_varint(data, pos)
        number, wire = tag >> 3, tag & 7
        if number == 0:
            raise WireError("field number 0 is invalid")
        if wire == WIRE_VARINT:
            value, pos = decode_varint(data, pos)
        elif wire == WIRE_LENGTH:
            length, pos = decode_varint(data, pos)
            if pos + length > len(data):
                raise WireError("truncated length-delimited field")
            value, pos = data[pos:pos + length], pos + length
        elif wire == WIRE_64BIT:
            value, pos = data[pos:pos + 8], pos + 8
            if len(value) != 8:
                raise WireError("truncated 64-bit field")
        elif wire == WIRE_32BIT:
            value, pos = data[pos:pos + 4], pos + 4
            if len(value) != 4:
                raise WireError("truncated 32-bit field")
        else:
            raise WireError(f"unsupported wire type {wire}")
        fields.append(RawField(number, wire, value))
    return fields


def _get(fields: Iterable[RawField], number: int) -> RawField | None:
    for f in fields:
        if f.number == number:
            return f
    return None



def _text_field(fields, number):
    f = _get(fields, number)
    if f is None:
        return ""
    if f.wire_type != WIRE_LENGTH or not isinstance(f.value, bytes):
        raise WireError("string field has the wrong wire type")
    try:
        return f.value.decode("utf-8")
    except UnicodeDecodeError:
        raise WireError("string field is not valid utf-8") from None


def _bytes_field(fields, number):
    f = _get(fields, number)
    if f is None:
        return b""
    if f.wire_type != WIRE_LENGTH or not isinstance(f.value, bytes):
        raise WireError("bytes field has the wrong wire type")
    return f.value


def _int_field(fields, number):
    f = _get(fields, number)
    if f is None:
        return 0
    if f.wire_type != WIRE_VARINT or not isinstance(f.value, int):
        raise WireError("integer field has the wrong wire type")
    return f.value

# --- Typed media submessages --------------------------------------------------
# Sub-field numbers follow the conventional Baileys StickerMessage /
# AudioMessage layout from memory.  ASSUMED_UNVERIFIED as a whole; unknown
# fields are preserved verbatim so a captured real message can be diffed
# against ours field by field.

@dataclass
class StickerMedia:
    url: str = ""
    mimetype: str = "image/webp"
    file_sha256: bytes = b""
    file_length: int = 0
    height: int = 512
    width: int = 512
    media_key: bytes = b""
    file_enc_sha256: bytes = b""
    direct_path: str = ""
    media_key_timestamp: int = 0
    is_animated: bool = False
    unknown: tuple[RawField, ...] = ()

    def encode(self) -> bytes:
        if not isinstance(self.is_animated, bool):
            raise WireError("is_animated must be a boolean")
        out = bytearray()
        if self.url:
            out += encode_string_field(1, self.url)
        if self.mimetype:
            out += encode_string_field(2, self.mimetype)
        if self.file_sha256:
            out += encode_length_field(3, self.file_sha256)
        if self.file_length:
            out += encode_varint_field(4, self.file_length)
        if self.height:
            out += encode_varint_field(5, self.height)
        if self.width:
            out += encode_varint_field(6, self.width)
        if self.media_key:
            out += encode_length_field(7, self.media_key)
        if self.file_enc_sha256:
            out += encode_length_field(8, self.file_enc_sha256)
        if self.direct_path:
            out += encode_string_field(9, self.direct_path)
        if self.media_key_timestamp:
            out += encode_varint_field(10, self.media_key_timestamp)
        if self.is_animated:
            out += encode_varint_field(13, 1)
        for f in self.unknown:
            out += f.encode()
        return bytes(out)

    @classmethod
    def decode(cls, data: bytes) -> "StickerMedia":
        known = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 13}
        fs = decode_fields(data)
        g = lambda n: _get(fs, n)
        return cls(
            url=_text_field(fs, 1), mimetype=_text_field(fs, 2),
            file_sha256=_bytes_field(fs, 3),
            file_length=_int_field(fs, 4), height=_int_field(fs, 5),
            width=_int_field(fs, 6), media_key=_bytes_field(fs, 7),
            file_enc_sha256=_bytes_field(fs, 8),
            direct_path=_text_field(fs, 9),
            media_key_timestamp=_int_field(fs, 10),
            is_animated=bool(_int_field(fs, 13)),
            unknown=tuple(f for f in fs if f.number not in known))


@dataclass
class AudioMedia:
    url: str = ""
    mimetype: str = "audio/ogg; codecs=opus"
    file_sha256: bytes = b""
    file_length: int = 0
    seconds: int = 0
    ptt: bool = True
    media_key: bytes = b""
    file_enc_sha256: bytes = b""
    direct_path: str = ""
    media_key_timestamp: int = 0
    waveform: bytes = b""  # conventionally field 19, 64 bytes 0..100
    unknown: tuple[RawField, ...] = ()

    def encode(self) -> bytes:
        if not isinstance(self.ptt, bool):
            raise WireError("ptt must be a boolean")
        out = bytearray()
        if self.url:
            out += encode_string_field(1, self.url)
        if self.mimetype:
            out += encode_string_field(2, self.mimetype)
        if self.file_sha256:
            out += encode_length_field(3, self.file_sha256)
        if self.file_length:
            out += encode_varint_field(4, self.file_length)
        if self.seconds:
            out += encode_varint_field(5, self.seconds)
        if self.ptt:
            out += encode_varint_field(6, 1)
        if self.media_key:
            out += encode_length_field(7, self.media_key)
        if self.file_enc_sha256:
            out += encode_length_field(8, self.file_enc_sha256)
        if self.direct_path:
            out += encode_string_field(9, self.direct_path)
        if self.media_key_timestamp:
            out += encode_varint_field(10, self.media_key_timestamp)
        if self.waveform:
            out += encode_length_field(19, self.waveform)
        for f in self.unknown:
            out += f.encode()
        return bytes(out)

    @classmethod
    def decode(cls, data: bytes) -> "AudioMedia":
        known = {1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 19}
        fs = decode_fields(data)
        g = lambda n: _get(fs, n)
        return cls(
            url=_text_field(fs, 1), mimetype=_text_field(fs, 2),
            file_sha256=_bytes_field(fs, 3),
            file_length=_int_field(fs, 4), seconds=_int_field(fs, 5),
            ptt=bool(_int_field(fs, 6)), media_key=_bytes_field(fs, 7),
            file_enc_sha256=_bytes_field(fs, 8),
            direct_path=_text_field(fs, 9),
            media_key_timestamp=_int_field(fs, 10),
            waveform=_bytes_field(fs, 19),
            unknown=tuple(f for f in fs if f.number not in known))


@dataclass
class AudioStickerMessage:
    sticker: StickerMedia = dc_field(default_factory=StickerMedia)
    audio: AudioMedia = dc_field(default_factory=AudioMedia)
    unknown: tuple[RawField, ...] = ()

    def encode(self) -> bytes:
        out = encode_length_field(AUDIO_STICKER_STICKER_FIELD.number,
                                  self.sticker.encode())
        out += encode_length_field(AUDIO_STICKER_AUDIO_FIELD.number,
                                   self.audio.encode())
        for f in self.unknown:
            out += f.encode()
        return out

    @classmethod
    def decode(cls, data: bytes) -> "AudioStickerMessage":
        fs = decode_fields(data)
        s = _get(fs, AUDIO_STICKER_STICKER_FIELD.number)
        a = _get(fs, AUDIO_STICKER_AUDIO_FIELD.number)
        known = {AUDIO_STICKER_STICKER_FIELD.number, AUDIO_STICKER_AUDIO_FIELD.number}
        for sub in (s, a):
            if sub is not None and (sub.wire_type != WIRE_LENGTH
                    or not isinstance(sub.value, bytes)):
                raise WireError("submessage has the wrong wire type")
        return cls(
            sticker=StickerMedia.decode(s.value) if s else StickerMedia(),
            audio=AudioMedia.decode(a.value) if a else AudioMedia(),
            unknown=tuple(f for f in fs if f.number not in known))


def encode_future_proof(msg: AudioStickerMessage) -> bytes:
    """FutureProofMessage{ audioStickerMessage=134: msg }  (CLAIMED)."""
    return encode_length_field(FUTURE_PROOF_AUDIO_STICKER_FIELD.number, msg.encode())


def decode_future_proof(data: bytes) -> AudioStickerMessage:
    f = _get(decode_fields(data), FUTURE_PROOF_AUDIO_STICKER_FIELD.number)
    if f is not None and (f.wire_type != WIRE_LENGTH
            or not isinstance(f.value, bytes)):
        raise WireError("audioStickerMessage has the wrong wire type")
    if f is None:
        raise WireError("no audioStickerMessage field "
                        f"{FUTURE_PROOF_AUDIO_STICKER_FIELD.number} present")
    return AudioStickerMessage.decode(f.value)


def encode_message_level(msg: AudioStickerMessage) -> bytes:
    """Alternative placement: Message{ audioStickerMessage=134: msg }."""
    return encode_length_field(MESSAGE_AUDIO_STICKER_FIELD.number, msg.encode())


def encode_sticker_plus_audio(sticker: StickerMedia, audio: AudioMedia) -> bytes:
    """Fallback shape some clients may accept: Message{sticker=26, audio=8}.

    Both numbers labelled above; this is the 'sticker+audioMessage' reading
    of the snippet.  Provided for verification A/B, not asserted to render
    as one combined audio sticker.
    """
    return (encode_length_field(MESSAGE_STICKER_FIELD.number, sticker.encode())
            + encode_length_field(MESSAGE_AUDIO_FIELD.number, audio.encode()))


@dataclass(frozen=True)
class ProtoExtensionPlan:
    """Clean extension plan -- no monkeypatching of generated code, ever."""
    steps: tuple[str, ...] = (
        "1. Capture a real audio-sticker stanza from an official client "
           "(own account, own devices) and diff its field tree against "
           "decode_fields() output here; promote/demote each FieldClaim.",
        "2. Add AudioStickerMessage + the verified parent field to the "
           "vendored .proto source the WA route already uses, regenerate "
           "bindings through the normal codegen path.",
        "3. Keep this pure-Python codec as the fallback/reference encoder; "
           "add a golden-bytes test from the captured stanza.",
        "4. Gate sending behind the route capability flag until a live "
           "send renders as a combined sticker on Android + iOS + Web.",
        "Never: patch generated *_pb2 modules at runtime, or reuse the "
           "snippet's code (credit Rabbit for the idea; implementation "
           "here is original).",
    )
