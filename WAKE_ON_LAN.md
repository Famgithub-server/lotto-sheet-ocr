# Wake-on-LAN Setup Guide (`WAKE_ON_LAN.md`)

Use this one-time guide so your **Windows Notebook** can power on your **Desktop PC** over the home LAN/Wi-Fi, wait for the server to boot, and automatically open the Lotto Sheet OCR web app in your browser.

> **Important:** Wake-on-LAN works most reliably when the **Desktop PC is connected via Ethernet cable** to your router. Your Notebook can remain on Wi-Fi on the same local network.

---

## Step 1: Find Your Desktop PC's MAC Address & IPv4 Address

On the **Desktop PC**, open **Command Prompt** and run:

```cmd
ipconfig /all
```

Look under your **Ethernet adapter** and write down:
- **Physical Address (MAC):** e.g. `D8-BB-C1-12-34-56`
- **IPv4 Address:** e.g. `192.168.1.100`

*(Recommended)* In your home router's admin page, add a **DHCP Reservation (Static IP)** for your Desktop PC so its IPv4 address never changes.

---

## Step 2: Enable Wake-on-LAN in BIOS/UEFI (Desktop PC)

1. Restart the Desktop PC and press `Del` or `F2` to enter BIOS/UEFI.
2. Locate Power Management / Advanced settings (names vary by motherboard):
   - **ASRock / ASUS / Gigabyte / MSI:** Enable **Wake on LAN** / **Power On By PCI-E** / **Resume By PCI-E Device**.
   - **ErP / EuP Ready:** Set to **Disabled** (ErP cuts standby power to the network card).
3. Save changes and exit BIOS.

---

## Step 3: Enable Wake-on-LAN in Windows Device Manager (Desktop PC)

1. Press `Win + X` → **Device Manager**.
2. Expand **Network adapters** → right-click your Ethernet adapter → **Properties**.
3. Open the **Power Management** tab and check:
   - [x] *Allow this device to wake the computer*
   - [x] *Only allow a magic packet to wake the computer*
4. Open the **Advanced** tab and set:
   - **Wake on Magic Packet** → `Enabled`
   - **Energy Efficient Ethernet / Green Ethernet** → `Disabled` (recommended if wake fails from shutdown)
5. Disable **Windows Fast Startup** (can block WoL on some motherboards):
   - Control Panel → **Power Options** → *Choose what the power buttons do* → uncheck *Turn on fast startup*.

---

## Step 4: Configure Firewall & Autostart (Desktop PC)

1. Right-click `scripts\setup_firewall.bat` → **Run as administrator** (opens TCP port `8000` on Private LAN).
2. Double-click `scripts\install_autostart.bat` (or right-click → **Run as administrator** so the Scheduled Task registers cleanly). It performs two setups:
   - Places a minimized startup shortcut (`LottoSheetOCR.lnk`) in your Windows Startup folder.
   - Registers a Windows Scheduled Task named `LottoOCRServer` so your Notebook's `wake_desktop.bat` can remotely trigger `schtasks /run /S <DESKTOP_IP> /TN "LottoOCRServer"` when the Desktop PC is already powered on but the server window was closed.
   - *(Tip for unattended boot)* If Windows stops at the lock screen after waking up, either enable Windows auto-login or change the `LottoOCRServer` trigger in Task Scheduler to **At startup**.

---

## Step 5: Configure `wake_desktop.bat` (Notebook)

1. Copy `scripts\wake_desktop.bat` and `scripts\wake_desktop.ps1` to your **Notebook** (keep them in the same folder, e.g., `Desktop\LottoWake\`).
2. Right-click `wake_desktop.bat` → **Edit**, and update:

```bat
set "DESKTOP_MAC=D8:BB:C1:12:34:56"
set "DESKTOP_IP=192.168.1.100"
```

*(Optional)* If your router uses a different subnet (e.g. `192.168.0.x`), set `BROADCAST_IP=192.168.0.255`.

3. Double-click `wake_desktop.bat` whenever you want to work. It runs a smart **3-case state machine**:
   - **Case 1 — Server Already Running:** Checks `http://<DESKTOP_IP>:8000/api/health` (2s timeout). If `200 OK`, opens your browser immediately and exits (`0`).
   - **Case 2 — Desktop PC Already ON, Server Stopped:** Pings `<DESKTOP_IP>`. If the PC responds, attempts to start the server remotely via `schtasks /run /S <DESKTOP_IP> /TN "LottoOCRServer"`, polls `/api/health` for up to 25s, and opens the browser once ready. If remote start fails or times out, displays a Thai popup alert and exits (`3`).
   - **Case 3 — Desktop PC OFF:** Sends Wake-on-LAN Magic Packets (UDP ports `9` and `7`), polls every 2s up to `TIMEOUT_SECONDS` (default `90`s), and opens the browser as soon as `/api/health` returns `200 OK`. If the PC responds to ping mid-wait and the server is still down after 20s, tries `schtasks /run` once as a fallback. On timeout, displays a Thai popup alert distinguishing *"PC never woke up"* (exit `2`) from *"PC woke up, server not ready"* (exit `3`).

### Exit Codes (`wake_desktop.ps1`)
| Code | Meaning |
| :--- | :--- |
| `0` | Server is online and browser opened successfully. |
| `1` | Invalid MAC address configuration. |
| `2` | Timeout: Desktop PC never responded to Wake-on-LAN ping (check power switch, LAN cable, BIOS WoL). |
| `3` | Desktop PC is ON/awake, but Lotto OCR server could not be started or did not respond in time. |

---

## Troubleshooting

| Issue | Fix |
| :--- | :--- |
| Desktop wakes from Sleep, not Shutdown | Disable **ErP Ready** in BIOS and disable **Fast Startup** in Windows Power Options. |
| Desktop is ON, remote `schtasks /run` fails | Run `install_autostart.bat` as Admin on Desktop; ensure the Notebook uses valid Windows credentials/permissions for RPC (`File and Printer Sharing` on Private LAN), or double-click `scripts\start_server.bat` on the Desktop. |
| Desktop wakes, but script times out | Check `setup_firewall.bat` was run as Admin, verify `DESKTOP_IP`, and confirm `start_server.bat` starts automatically. |
| Router drops magic packet from Wi-Fi | Try setting `BROADCAST_IP` to your subnet broadcast (e.g. `192.168.1.255`) instead of `255.255.255.255`. |
