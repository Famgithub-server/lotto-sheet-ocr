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
2. Double-click `scripts\install_autostart.bat` to place a minimized startup shortcut in your Windows Startup folder.
   - *(Tip for unattended boot)* If Windows stops at the lock screen after waking up, either enable Windows auto-login or create a Task Scheduler entry pointing to `scripts\start_server.bat` with trigger **At startup**.

---

## Step 5: Configure `wake_desktop.bat` (Notebook)

1. Copy `scripts\wake_desktop.bat` and `scripts\wake_desktop.ps1` to your **Notebook** (keep them in the same folder, e.g., `Desktop\LottoWake\`).
2. Right-click `wake_desktop.bat` → **Edit**, and update:

```bat
set "DESKTOP_MAC=D8:BB:C1:12:34:56"
set "DESKTOP_IP=192.168.1.100"
```

*(Optional)* If your router uses a different subnet (e.g. `192.168.0.x`), set `BROADCAST_IP=192.168.0.255`.

3. Double-click `wake_desktop.bat` whenever you want to work:
   - Sends the Wake-on-LAN Magic Packet (UDP ports `9` and `7`).
   - Polls `http://<DESKTOP_IP>:8000/api/health` every 2 seconds.
   - Opens your default browser to the Lotto Sheet OCR app as soon as the Desktop PC is ready!

---

## Troubleshooting

| Issue | Fix |
| :--- | :--- |
| Desktop wakes from Sleep, not Shutdown | Disable **ErP Ready** in BIOS and disable **Fast Startup** in Windows Power Options. |
| Desktop wakes, but script times out | Check `setup_firewall.bat` was run as Admin, verify `DESKTOP_IP`, and confirm `start_server.bat` starts automatically. |
| Router drops magic packet from Wi-Fi | Try setting `BROADCAST_IP` to your subnet broadcast (e.g. `192.168.1.255`) instead of `255.255.255.255`. |
