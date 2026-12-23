# ruff: noqa: E402, F401, F811, F821, F822
from __future__ import annotations

if not globals().get('__load_split_active__'):
    import importlib as _il
    if __package__:
        _pm = _il.import_module(__package__) if 'router_ssh_proxy' == '__init__' else _il.import_module('.router_ssh_proxy', __package__)
        globals().update({k: v for k, v in _pm.__dict__.items() if not k.startswith('__')})

_LOG = logging.getLogger(__name__)
TAP_VERSION = "2"
TAP_MAGIC = b"UH"
_MAX_TAP_PAYLOAD = 1024
_HEARTBEAT_TIMEOUT_S = 75.0
_BACKOFF_STEPS = (2.0, 5.0, 15.0, 30.0, 60.0)
_DEFAULT_DIRECT_PORT = 18890
_VALID_MODES = ("ssh_tunnel", "lan_direct")
class _LanDirectFallbackError(ConnectionError):
    """Raised when lan_direct fails prior to initial handshake so SSH tunnel can take over."""
_HCI_SUBEVT_LE_ADV_REPORT = 0x02
_HCI_SUBEVT_LE_EXT_ADV_REPORT = 0x0D
_LEGACY_REPORT_FIXED = 10   # event_type(1)+addr_type(1)+addr(6)+data_len(1)+rssi(1)
_EXT_REPORT_FIXED = 24      # ...+rssi(1) at +13, data_len(1) at +23
_CORE = get_native_core()
_PARSE_HCI_LE_ADV_REPORTS = _CORE.parse_hci_le_adv_reports
_HCI_TAP_DECODER = _CORE.HciTapDecoder
def parse_hci_le_adv_reports(
    payload: bytes | bytearray | memoryview,
    *,
    source_node: str = "",
    rx_mono: float = 0.0,
    filter_relevant: bool = True,
) -> list[Advertisement]:
    """Decode one HCI LE Meta Event payload (starting at ``subevent``) into Advertisements."""
    raw = payload if type(payload) is bytes else bytes(payload)
    if len(raw) < 2:
        return []
    return [
        Advertisement(
            mac=mac,
            rssi=rssi,
            address_type=atype,
            name=name,
            service_data=svc,
            manufacturer_data=mfr,
            mesh_messages=mesh_msgs,
            mesh_beacons=mesh_bcns,
            source_node=source_node,
            rx_mono=rx_mono,
        )
        for mac, rssi, atype, name, svc, mfr, mesh_msgs, mesh_bcns in _PARSE_HCI_LE_ADV_REPORTS(
            raw, filter_relevant
        )
    ]
class TapFrameReader:
    """Incremental parser for ``b'UH' + u16_le(len) + payload`` tap frames."""

    __slots__ = ("_buf", "heartbeats")

    def __init__(self) -> None:
        self._buf = bytearray()
        self.heartbeats = 0

    def feed(self, chunk: bytes) -> list[bytes]:
        if chunk:
            self._buf.extend(chunk)
        frames: list[bytes] = []
        buf = self._buf
        while len(buf) >= 4:
            if buf[0] != 0x55 or buf[1] != 0x48:
                idx = buf.find(TAP_MAGIC)
                if idx < 0:
                    # Keep a single trailing 'U' in case the magic splits across reads.
                    if buf[-1] == 0x55:
                        del buf[:-1]
                    else:
                        buf.clear()
                    break
                del buf[:idx]
                if len(buf) < 4:
                    break
            plen = buf[2] | (buf[3] << 8)
            if plen > _MAX_TAP_PAYLOAD:
                del buf[:1]
                continue
            total = 4 + plen
            if len(buf) < total:
                break
            if plen == 0:
                self.heartbeats += 1
            else:
                frames.append(bytes(buf[4:total]))
            del buf[:total]
        return frames
# ---------------------------------------------------------------------------
# Router-side RAM-only probe, tap daemon, stream reader, and restore scripts
# ---------------------------------------------------------------------------

_ROUTER_PROBE_SH = r'''
echo "MODEL=$(uci -q get misc.hardware.model 2>/dev/null || tr -d '\0' </proc/device-tree/model 2>/dev/null || uname -m)"
echo "ARCH=$(uname -m)"
PID=$(pidof miio_bt 2>/dev/null | awk '{print $1}')
echo "MIIO_BT_PID=${PID:-0}"
TTY=""
if [ -f /tmp/unihome_bt_tap.tty ]; then
  SAVED_TTY=$(cat /tmp/unihome_bt_tap.tty 2>/dev/null)
  if [ -n "$SAVED_TTY" ] && [ -L "$SAVED_TTY" ] && [ -e "${SAVED_TTY}.real" ]; then
    TTY="$SAVED_TTY"
  fi
fi
if [ -z "$TTY" ] && [ -n "$PID" ]; then
  TTY=$(ls -l /proc/$PID/fd 2>/dev/null | awk '$(NF-1)=="->" && $(NF-2)!~/^[012]$/ && $NF ~ /^\/dev\/tty/ && $NF !~ /^\/dev\/(tty|ttyS0)$/{print $NF; exit}')
fi
if [ -z "$TTY" ] && [ -L /dev/ttyMSM1 ] && [ -e /dev/ttyMSM1.real ]; then
  TTY=/dev/ttyMSM1
elif [ -z "$TTY" ] && [ -e /dev/ttyMSM1 ]; then
  TTY=/dev/ttyMSM1
fi
echo "TTY=$TTY"
LUA_OK=$(lua -e 'local ok,p=pcall(require,"posix"); print((ok and p and type(p.openpty)=="function" and type(p.poll)=="function" and type(p.socket)=="function") and 1 or 0)' 2>/dev/null || echo 0)
echo "LUA_POSIX=${LUA_OK:-0}"
TAP_UP=0
if [ -S /tmp/unihome_bt_tap.sock ] && [ -f /tmp/unihome_bt_tap.pid ]; then
  TP=$(cat /tmp/unihome_bt_tap.pid 2>/dev/null)
  [ -n "$TP" ] && kill -0 "$TP" 2>/dev/null && TAP_UP=1
fi
echo "TAP_RUNNING=$TAP_UP"
RPC_OK=$(lua -e 'local ok,n=pcall(require,"nixio"); if not ok then print(0); os.exit(0) end; local s=n.connect("127.0.0.1",54322); if s then pcall(function() s:close() end); print(1) else print(0) end' 2>/dev/null || echo 0)
echo "MIIO_RPC_OK=${RPC_OK:-0}"
'''.strip()
_ROUTER_TAP_LUA = r'''
local p = require("posix")
local tty_path, real_path, sock_path, init_cflag_str = arg[1], arg[2], arg[3], arg[4]
local init_cflag = tonumber(init_cflag_str) or -2147476296

local running = true
pcall(p.signal, p.SIGTERM, function() running = false end)
pcall(p.signal, p.SIGINT, function() running = false end)

local function set_raw(fd, cflag)
  local t = p.tcgetattr(fd)
  if not t then return nil end
  t.iflag = 1
  t.oflag = 0
  t.lflag = 0
  t.cflag = cflag
  t.cc = t.cc or {}
  t.cc[p.VMIN] = 1
  t.cc[p.VTIME] = 0
  return p.tcsetattr(fd, p.TCSANOW, t)
end

local uart = assert(p.open(real_path, p.O_RDWR + p.O_NOCTTY + p.O_NONBLOCK))
set_raw(uart, init_cflag)
pcall(p.tcflush, uart, p.TCIOFLUSH)

local m, s = assert(p.openpty())
local sname = assert(p.ptsname(m))
set_raw(s, init_cflag)
set_raw(m, init_cflag)
p.fcntl(m, p.F_SETFL, p.O_NONBLOCK)

os.execute("ln -sf " .. sname .. " " .. tty_path)

pcall(p.unlink, sock_path)
local srv = assert(p.socket(p.AF_UNIX, p.SOCK_STREAM, 0))
p.fcntl(srv, p.F_SETFL, p.O_NONBLOCK)
assert(p.bind(srv, {family = p.AF_UNIX, path = sock_path}))
assert(p.listen(srv, 4))

local last_cflag = init_cflag
local function q_new()
  return {parts = {}, head = 1, tail = 0, len = 0}
end

local function q_push(q, s)
  if s and #s > 0 then
    q.tail = q.tail + 1
    q.parts[q.tail] = s
    q.len = q.len + #s
  end
end

local function q_drain(fd, q)
  while q.head <= q.tail do
    local s = q.parts[q.head]
    local w, _err, eno = p.write(fd, s)
    if w and w > 0 then
      q.len = q.len - w
      if w >= #s then
        q.parts[q.head] = nil
        q.head = q.head + 1
      else
        q.parts[q.head] = s:sub(w + 1)
      end
    elseif eno == p.EAGAIN or eno == p.EINTR then
      break
    else
      return nil
    end
  end
  if q.head > q.tail then
    q.head = 1
    q.tail = 0
    q.len = 0
  end
  return true
end

local to_pty = q_new()
local to_uart = q_new()
local clients = {} -- array of {fd=int, out=queue}

local h4_buf = ""
local function pack_uh(payload)
  local n = #payload
  local lo = n % 256
  local hi = math.floor(n / 256)
  return "UH" .. string.char(lo, hi) .. payload
end

local function ad_is_relevant(buf, pos, ad_len)
  local stop = pos + ad_len - 1
  if stop >= pos + 2 and buf:byte(pos) == 2 and buf:byte(pos + 1) == 0x01 then
    pos = pos + 3
  end
  while pos <= stop do
    local ln = buf:byte(pos)
    pos = pos + 1
    if not ln or ln == 0 or pos + ln - 1 > stop then break end
    local ad_type = buf:byte(pos)
    if ad_type == 0x29 or ad_type == 0x2A or ad_type == 0x2B then
      if ln >= 2 then return true end
    elseif ad_type == 0x16 then
      if ln >= 3 then
        local lo, hi = buf:byte(pos + 1, pos + 2)
        local u16 = lo + hi * 256
        if u16 == 0xFE95 or u16 == 0xFCD2 or u16 == 0x1827 or u16 == 0x1828
           or u16 == 0xFDCD or u16 == 0x181A or u16 == 0xFD3D
           or u16 == 0x181C or u16 == 0x181E then
          return true
        end
      end
    elseif ad_type == 0xFF then
      if ln >= 3 then
        local lo, hi = buf:byte(pos + 1, pos + 2)
        if lo + hi * 256 == 0x0969 then return true end
      end
    elseif ad_type == 0x02 or ad_type == 0x03 then
      local end_pos = pos + ln - 1
      local idx = pos + 1
      while idx + 1 <= end_pos do
        local lo, hi = buf:byte(idx, idx + 1)
        local u16 = lo + hi * 256
        if u16 == 0x1827 or u16 == 0x1828 or u16 == 0xFE95 then
          return true
        end
        idx = idx + 2
      end
    end
    pos = pos + ln
  end
  return false
end

local function extract_hci_adv(buf, pkt_len)
  if buf:byte(2) ~= 0x3E or pkt_len < 5 then return nil end
  local payload = buf:sub(4, pkt_len)
  local n = #payload
  if n < 2 then return nil end
  local sub = payload:byte(1)
  local num = payload:byte(2)
  if num == 0 then return nil end
  if sub == 0x02 then
    local off = 3
    for _ = 1, num do
      if off + 9 > n then break end
      local dlen = payload:byte(off + 8)
      local nxt = off + 10 + dlen
      if nxt - 1 > n then break end
      local rssi = payload:byte(off + 9 + dlen)
      if dlen > 0 and rssi ~= 127 and ad_is_relevant(payload, off + 9, dlen) then
        return payload
      end
      off = nxt
    end
    return nil
  elseif sub == 0x0D then
    local off = 3
    for _ = 1, num do
      if off + 23 > n then break end
      local rssi = payload:byte(off + 13)
      local dlen = payload:byte(off + 23)
      local nxt = off + 24 + dlen
      if nxt - 1 > n then break end
      if dlen > 0 and rssi ~= 127 and ad_is_relevant(payload, off + 24, dlen) then
        return payload
      end
      off = nxt
    end
    return nil
  end
  return nil
end

local function enqueue_clients(frame)
  local i = 1
  while i <= #clients do
    local c = clients[i]
    if c.out.len + #frame <= 32768 then
      q_push(c.out, frame)
    end
    i = i + 1
  end
end

local function feed_h4(chunk)
  h4_buf = h4_buf .. chunk
  while #h4_buf > 0 do
    local ptype = h4_buf:byte(1)
    local pkt_len = nil
    if ptype == 4 then
      if #h4_buf < 3 then break end
      pkt_len = 3 + h4_buf:byte(3)
    elseif ptype == 2 then
      if #h4_buf < 5 then break end
      local b4, b5 = h4_buf:byte(4, 5)
      pkt_len = 5 + b4 + b5 * 256
    elseif ptype == 3 then
      if #h4_buf < 4 then break end
      pkt_len = 4 + h4_buf:byte(4)
    elseif ptype == 5 then
      if #h4_buf < 5 then break end
      local b4, b5 = h4_buf:byte(4, 5)
      pkt_len = 5 + b4 + (b5 % 64) * 256
    else
      -- Resync on unexpected H4 byte
      local nxt = h4_buf:find("[\2\3\4\5]", 2)
      if not nxt then
        h4_buf = ""
        break
      end
      h4_buf = h4_buf:sub(nxt)
    end
    if pkt_len then
      if #h4_buf < pkt_len then break end
      if ptype == 4 then
        local adv_pl = extract_hci_adv(h4_buf, pkt_len)
        if adv_pl then
          enqueue_clients(pack_uh(adv_pl))
        end
      end
      h4_buf = h4_buf:sub(pkt_len + 1)
    end
  end
  if #h4_buf > 8192 then
    h4_buf = h4_buf:sub(-2048)
  end
end

local fds = {
  [uart] = {events = {IN = true, OUT = false}},
  [m]    = {events = {IN = true, OUT = false}},
  [srv]  = {events = {IN = true}},
}

local function close_client(idx)
  local c = table.remove(clients, idx)
  if c then
    fds[c.fd] = nil
    pcall(p.close, c.fd)
  end
end

local hb_frame = "UH\0\0"
local last_hb = os.time()
local last_termios_at = os.time()

while running do
  local now = os.time()
  if now - last_hb >= 25 then
    last_hb = now
    for i = 1, #clients do
      if clients[i].out.len == 0 then
        q_push(clients[i].out, hb_frame)
      end
    end
  end

  if (now - last_termios_at) >= 2 then
    last_termios_at = now
    local tm = p.tcgetattr(m)
    if tm and tm.cflag and tm.cflag ~= last_cflag then
      last_cflag = tm.cflag
      set_raw(uart, last_cflag)
    end
  end

  fds[uart].events.IN = (to_pty.len < 65536)
  fds[uart].events.OUT = (to_uart.len > 0)
  fds[m].events.IN = (to_uart.len < 65536)
  fds[m].events.OUT = (to_pty.len > 0)
  for i = 1, #clients do
    local c = clients[i]
    local entry = fds[c.fd]
    if entry then
      entry.events.OUT = (c.out.len > 0)
    end
  end

  local n = p.poll(fds, 250)
  if n and n > 0 then
    local ur = fds[uart].revents
    if ur and (ur.HUP or ur.NVAL) then running = false end
    if ur and ur.ERR then last_termios_at = 0 end
    if running and ur and ur.IN then
      local h4_chunks = {}
      while to_pty.len < 65536 do
        local chunk, _e, eno = p.read(uart, 4096)
        if not chunk or #chunk == 0 then
          if chunk == "" or (chunk == nil and eno ~= p.EAGAIN and eno ~= p.EINTR) then
            running = false
          end
          break
        end
        q_push(to_pty, chunk)
        h4_chunks[#h4_chunks + 1] = chunk
      end
      if #h4_chunks > 0 then
        feed_h4(table.concat(h4_chunks))
      end
      if to_pty.len > 0 then
        if not q_drain(m, to_pty) then running = false end
      end
    end
    if running and ur and ur.OUT and to_uart.len > 0 then
      if not q_drain(uart, to_uart) then running = false end
    end

    local mr = fds[m].revents
    if mr and (mr.HUP or mr.NVAL) then running = false end
    if mr and mr.ERR then last_termios_at = 0 end
    if running and mr and mr.IN then
      while to_uart.len < 65536 do
        local chunk, _e, eno = p.read(m, 4096)
        if not chunk or #chunk == 0 then
          if chunk == "" or (chunk == nil and eno ~= p.EAGAIN and eno ~= p.EINTR) then
            running = false
          end
          break
        end
        q_push(to_uart, chunk)
      end
      if to_uart.len > 0 then
        if not q_drain(uart, to_uart) then running = false end
      end
    end
    if running and mr and mr.OUT and to_pty.len > 0 then
      if not q_drain(m, to_pty) then running = false end
    end

    local sr = fds[srv].revents
    if sr and sr.IN then
      while true do
        local cfd = p.accept(srv)
        if not cfd then break end
        p.fcntl(cfd, p.F_SETFL, p.O_NONBLOCK)
        if #clients >= 2 then close_client(1) end
        local cq = q_new()
        q_push(cq, hb_frame)
        clients[#clients + 1] = {fd = cfd, out = cq}
        fds[cfd] = {events = {IN = true, OUT = true}}
      end
    end

    local i = 1
    while i <= #clients do
      local c = clients[i]
      local cr = fds[c.fd] and fds[c.fd].revents
      local dead = false
      if cr and (cr.ERR or cr.HUP or cr.NVAL) then
        dead = true
      elseif cr and cr.IN then
        local d, _e, eno = p.read(c.fd, 256)
        if d == "" or (d == nil and eno ~= p.EAGAIN and eno ~= p.EINTR) then
          dead = true
        end
      end
      if not dead and c.out.len > 0 then
        if not q_drain(c.fd, c.out) then dead = true end
      end
      if dead then
        close_client(i)
      else
        i = i + 1
      end
    end
  end
end

for i = #clients, 1, -1 do close_client(i) end
pcall(p.close, srv)
pcall(p.unlink, sock_path)
pcall(p.close, s)
pcall(p.close, m)
pcall(p.close, uart)
'''.strip()
