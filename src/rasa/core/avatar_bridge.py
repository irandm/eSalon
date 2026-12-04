"""
WebSocket bridge for avatar state commands.
"""

import json
import asyncio
import logging
from typing import Optional, Set

import websockets
from websockets.server import WebSocketServerProtocol

from .config_store import config_to_dict, apply_updates, save_overrides

logger = logging.getLogger("rasa.avatar_bridge")


class AvatarBridge:
    """
    WebSocket server that relays state commands to connected renderer clients.

    Also serves the no-code Control Center: it sends the live configuration to
    each renderer on connect and applies/persists configuration changes the
    dashboard pushes back.
    """

    def __init__(self, config):
        self._config = config        # full RasaConfig (for the Control Center)
        self.cfg = config.avatar      # convenience handle for server settings
        self._clients: Set[WebSocketServerProtocol] = set()
        self._server = None
        self._current_state = self.cfg.default_state
        self._current_intensity = 0.5

    async def start(self):
        """Start the WebSocket server."""
        self._server = await websockets.serve(
            self._handle_client,
            self.cfg.websocket_host,
            self.cfg.websocket_port,
        )
        logger.info(
            f"Avatar WebSocket server started on "
            f"ws://{self.cfg.websocket_host}:{self.cfg.websocket_port}"
        )

    async def _handle_client(self, websocket: WebSocketServerProtocol, path: str = ""):
        """Handle a new renderer connection."""
        self._clients.add(websocket)
        client_id = id(websocket)
        logger.info(f"Avatar client connected: {client_id}")

        await self._send_to_client(websocket, {
            "type": "state_change",
            "state": self._current_state,
            "intensity": self._current_intensity,
        })
        # Hand the renderer the live configuration so the Control Center can
        # populate itself with the real running values.
        await self._send_config_snapshot(websocket)

        try:
            async for message in websocket:
                try:
                    data = json.loads(message)
                    msg_type = data.get("type")
                    if msg_type == "animation_complete":
                        logger.debug(f"Avatar animation complete: {data.get('state')}")
                    elif msg_type == "ping":
                        await self._send_to_client(websocket, {"type": "pong"})
                    elif msg_type == "request_config":
                        await self._send_config_snapshot(websocket)
                    elif msg_type == "config_update":
                        await self._handle_config_update(websocket, data.get("config") or {})
                except json.JSONDecodeError:
                    pass
        except websockets.exceptions.ConnectionClosed:
            pass
        finally:
            self._clients.discard(websocket)
            logger.info(f"Avatar client disconnected: {client_id}")

    async def _send_config_snapshot(self, websocket: WebSocketServerProtocol):
        """Send the live (secret-free) configuration to a single client."""
        await self._send_to_client(websocket, {
            "type": "config_snapshot",
            "config": config_to_dict(self._config),
        })

    async def _handle_config_update(self, websocket: WebSocketServerProtocol, updates: dict):
        """
        Apply a no-code config change from the dashboard onto the live config,
        persist it so it survives a restart, then acknowledge with the fresh
        snapshot. Other connected renderers are kept in sync too.
        """
        applied = apply_updates(self._config, updates)
        if applied:
            save_overrides(updates)

        snapshot = config_to_dict(self._config)
        # Acknowledge to the sender...
        await self._send_to_client(websocket, {
            "type": "config_ack",
            "applied": applied,
            "config": snapshot,
        })
        # ...and push the new truth to every other renderer.
        for client in list(self._clients):
            if client is websocket:
                continue
            await self._send_to_client(client, {
                "type": "config_snapshot",
                "config": snapshot,
            })

    async def _send_to_client(self, client: WebSocketServerProtocol, data: dict):
        """Send JSON to a single client."""
        try:
            await client.send(json.dumps(data))
        except websockets.exceptions.ConnectionClosed:
            self._clients.discard(client)

    async def broadcast(self, data: dict):
        """Send data to all connected clients."""
        if not self._clients:
            return

        import time
        data["timestamp"] = time.time()

        # Serialize once for all clients rather than re-encoding per client.
        payload = json.dumps(data)

        dead_clients = set()
        for client in self._clients:
            try:
                await client.send(payload)
            except websockets.exceptions.ConnectionClosed:
                dead_clients.add(client)

        if dead_clients:
            self._clients -= dead_clients

    async def set_state(
        self,
        state: str,
        intensity: float = 0.5,
        response_text: Optional[str] = None,
    ):
        """Update the avatar state on all connected renderers."""
        self._current_state = state
        self._current_intensity = intensity

        message = {
            "type": "state_change",
            "state": state,
            "intensity": intensity,
        }
        if response_text:
            message["response_text"] = response_text

        await self.broadcast(message)
        logger.debug(f"Avatar state → {state} (intensity={intensity})")

    async def set_speaking(self, text: str):
        """Transition to speaking state."""
        await self.set_state("speaking", intensity=0.85, response_text=text)

    async def set_listening(self):
        """Transition to listening state."""
        await self.set_state("listening", intensity=0.8)

    async def set_idle(self):
        """Transition to idle state."""
        await self.set_state("idle", intensity=0.45)


    async def send_face_update(self, count: int, gaze_x: float, gaze_y: float,
                               engagement: float = 0.0, is_new: bool = False):
        """Drive the avatar's existing gaze rig (handleFaceUpdate in index.html).
        gaze_x/gaze_y ∈ [-1,1]; the renderer lerps them into head/eye rotation."""
        await self.broadcast({
            "type": "face_update",
            "count": int(count),
            "gazeX": round(gaze_x, 3),
            "gazeY": round(gaze_y, 3),
            "engagement": round(engagement, 3),
            "is_new": bool(is_new),
        })

    async def send_active_speaker(self, person_id: Optional[str], name: str = "",
                                 role: str = "", track_id: Optional[int] = None,
                                 active: bool = True):
        """Tell the dashboard who is currently locked in conversation, so it can
        badge them in the directory / gallery. active=False clears the highlight."""
        await self.broadcast({
            "type": "active_speaker_update",
            "active": active,
            "person_id": person_id or "",
            "name": name or "",
            "role": role or "",
            "track_id": track_id,
        })
        logger.debug("Active speaker → %s (%s) active=%s", person_id, name, active)

    async def trigger_greeting(self):
        """Trigger the greeting animation."""
        await self.set_state("waving", intensity=1.0)

    async def set_thinking_text(self, text: str):
        """Display or clear an overlay status message."""
        await self.broadcast({
            "type": "thinking_text",
            "text": text,
        })
        if text:
            logger.debug(f"Thinking text → \"{text[:60]}\"")

    async def start_camera_pip(self, snapshot_b64: str):
        """Show a snapshot in the picture-in-picture overlay."""
        await self.broadcast({
            "type": "camera_pip",
            "action": "show",
            "image": snapshot_b64,
        })
        logger.debug("Camera PiP → show")

    async def update_camera_pip(self, snapshot_b64: str):
        """Update the PiP overlay with a new frame."""
        await self.broadcast({
            "type": "camera_pip",
            "action": "update",
            "image": snapshot_b64,
        })

    async def stop_camera_pip(self):
        """Hide the picture-in-picture overlay."""
        await self.broadcast({
            "type": "camera_pip",
            "action": "hide",
        })
        logger.debug("Camera PiP → hide")

    async def show_idle_roast(self, roast_text: str, thinking_text: str = ""):
        """Display an engagement message above the avatar."""
        if thinking_text:
            await self.set_thinking_text(thinking_text)
            await asyncio.sleep(1.5)
        await self.broadcast({
            "type": "idle_roast",
            "text": roast_text,
        })
        logger.debug(f"Idle roast → \"{roast_text[:60]}\"")

    async def clear_overlay_text(self):
        """Clear all overlay text."""
        await self.broadcast({"type": "thinking_text", "text": ""})
        await self.broadcast({"type": "idle_roast", "text": ""})

    async def stop(self):
        """Shut down the WebSocket server."""
        if self._server:
            self._server.close()
            await self._server.wait_closed()
            logger.info("Avatar WebSocket server stopped")

    @property
    def client_count(self) -> int:
        return len(self._clients)
