"""Loopback SSH peer for SshLoopbackTest. All axes and motor writes are in memory."""
import importlib.util
import io
import json
import pathlib
import queue
import socket
import sys
import time

import paramiko
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey


def new_ed25519():
    pem = Ed25519PrivateKey.generate().private_bytes(serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH, serialization.BestAvailableEncryption(b"test-only"))
    return pem, paramiko.Ed25519Key.from_private_key(io.StringIO(pem.decode()), password="test-only")


class Server(paramiko.ServerInterface):
    def __init__(self, user_key):
        self.user_key = user_key
        self.requests = queue.Queue()

    def get_allowed_auths(self, username):
        return "publickey" if self.user_key else "password"

    def check_auth_publickey(self, username, key):
        if username == "tester" and key == self.user_key:
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_auth_password(self, username, password):
        if not self.user_key and (username, password) == ("tester", "test-only"):
            return paramiko.AUTH_SUCCESSFUL
        return paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        self.requests.put((channel, command))
        return True

    def next_command(self, transport, expected):
        opened = transport.accept(15)
        channel, command = self.requests.get(timeout=15)
        assert opened is channel and expected in command
        return channel


class FakeHand:
    def __init__(self):
        self.pose = [11, 22, 33, 44, 55, 66]
        self.writes = 0

    def start(self):
        return self.pose.copy()

    def read_positions(self):
        return self.pose.copy()

    def set_pose(self, values, velocities):
        self.pose = values.copy()
        self.writes += 1


def main(folder, bridge_path, mode):
    spec = importlib.util.spec_from_file_location("robot_double", bridge_path)
    adapter = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(adapter)
    if mode == "ed25519":
        pem, user_key = new_ed25519()
        (folder / "identity").write_bytes(pem)
        _, host_key = new_ed25519()
    else:
        user_key, host_key = None, paramiko.RSAKey.generate(2048)
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(15)
        port = listener.getsockname()[1]
        (folder / "known_hosts").write_text(
            f"[127.0.0.1]:{port} {host_key.get_name()} {host_key.get_base64()}\n", encoding="ascii")
        (folder / "port.tmp").write_text(str(port), encoding="ascii")
        (folder / "port.tmp").replace(folder / "port")
        client, _ = listener.accept()
        transport = paramiko.Transport(client)
        server = Server(user_key)
        try:
            transport.add_server_key(host_key)
            transport.start_server(server=server)
            upload = server.next_command(transport, b"mktemp")
            assert b"".join(iter(lambda: upload.recv(4096), b"")) == bridge_path.read_bytes()
            upload.send_exit_status(0)
            upload.close()
            channel = server.next_command(transport, b"python3 -u ~/.hand_workbench/bridge_")
            hand = FakeHand()
            motion = adapter.Session(hand, lambda event: channel.sendall((json.dumps(event) + "\n").encode()))
            motion.start()
            buffer, commands = b"", []
            while transport.is_active() and not channel.closed and not channel.eof_received:
                if channel.recv_ready():
                    buffer += channel.recv(4096)
                    while b"\n" in buffer:
                        row, buffer = buffer.split(b"\n", 1)
                        request = json.loads(row)
                        commands.append(request)
                        motion.handle(request, time.monotonic())
                motion.tick()
                time.sleep(.004)
            motion.cancel()
            assert next(c for c in commands if c["command"] != "ping")["command"] == "stop"
            assert any(c.get("recovery_id") is not None for c in commands)
            assert hand.writes > 0 and hand.pose == [11, 22, 54, 44, 55, 66], hand.pose
        finally:
            transport.close()


if __name__ == "__main__":
    main(pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2]), sys.argv[3])
