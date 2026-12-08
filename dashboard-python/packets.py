"""The binary LoRa protocol (version 1) and its signatures.

Node -> coordination point:
    version, node number, sequence (4), unix time (4), type, payload length,
    payload, signature (8)

Coordination point -> nodes:
    version, 0, message id (2), unix time (4), template id,
    target count (0 = all), target node numbers, text length, text, signature (8)
"""
import hashlib
import hmac
import struct

VERSION = 1
HEARTBEAT, ALERT, ACK = 1, 2, 3
HEADER = struct.Struct(">BBIIBB")
SIGNATURE_LENGTH = 8

# Payload layout per message type
PAYLOADS = {
    HEARTBEAT: struct.Struct(">BHHH"),  # battery %, millivolt, crowd, last shown message id
    ALERT: struct.Struct(">BB"),        # kind, count
    ACK: struct.Struct(">HB"),          # message id, 1 = shown on screen
}


def sign(master_key, name, data):
    """HMAC-SHA256 cut to 8 bytes. Every node (and the coordinator) has its own derived key."""
    key = hmac.new(master_key.encode(), ("node:" + name).encode(), hashlib.sha256).digest()
    return hmac.new(key, data, hashlib.sha256).digest()[:SIGNATURE_LENGTH]


def encode_inbound(master_key, node, sequence, sent_at, kind, *values):
    payload = PAYLOADS[kind].pack(*values)
    body = HEADER.pack(VERSION, node["number"], sequence, int(sent_at), kind, len(payload)) + payload
    return body + sign(master_key, node["id"], body)


def parse_inbound(packet):
    """Split a raw packet into its fields. Raises ValueError if it is broken."""
    if len(packet) < HEADER.size + SIGNATURE_LENGTH:
        raise ValueError("Pakket te kort")
    version, number, sequence, sent_at, kind, length = HEADER.unpack_from(packet)
    if version != VERSION:
        raise ValueError(f"Onbekende protocolversie {version}")
    if len(packet) != HEADER.size + length + SIGNATURE_LENGTH:
        raise ValueError("Lengte klopt niet")
    return {
        "number": number, "sequence": sequence, "sent_at": sent_at, "type": kind,
        "payload": packet[HEADER.size:-SIGNATURE_LENGTH],
        "signed": packet[:-SIGNATURE_LENGTH],
        "signature": packet[-SIGNATURE_LENGTH:],
    }


def encode_outbound(master_key, message, target_numbers):
    """target_numbers is empty when the message goes to all nodes."""
    text = (message["freeText"] or "").encode()
    body = struct.pack(">BBHIBB", VERSION, 0, message["id"], int(message["sentAt"]),
                       message["templateId"], len(target_numbers))
    body += bytes(target_numbers) + bytes([len(text)]) + text
    return body + sign(master_key, "coordinator", body)
