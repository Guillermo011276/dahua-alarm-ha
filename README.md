<p align="center"><img src="custom_components/dahua_alarm/brand/icon@2x.png" width="140" alt="Dahua All-in-One icon"></p>

# Dahua All-in-One for Home Assistant

[![Sponsor](https://img.shields.io/badge/Sponsor-%E2%9D%A4-db61a2?logo=githubsponsors&logoColor=white)](https://github.com/sponsors/Guillermo011276)

Home Assistant integration for Dahua equipment: AirShield alarm hubs (tested with the ARC3000H and ARC3800H), cameras, door phones, indoor monitors, recorders and managed switches (tested with the DH-CS4010-8ET-110). It connects **directly on the local network** (recommended, see [Local connection](#local-connection-recommended)) or through the DoLynk Open IoT cloud API. Neither mode needs Home Assistant to be exposed to the internet.

> **Status:** public beta (0.60.0b1). Do not rely on it as the only way to control your alarm: keep DMSS, the keypad or the key fob at hand and, after arming or disarming, check that every area changed. **Tested only with the hubs listed in [Tested hardware](#tested-hardware).** Other Dahua hubs and accessories may work but are untested.
>
> This is an independent project. It is not affiliated with, endorsed by, or supported by Dahua Technology.
>
> Manual: [English](docs/MANUAL-EN.md) · [Spanish](docs/MANUAL-ES.md).

## Why Dahua All-in-One
**Your alarm, cameras, door phone, recorder and network switch, in one integration.** Set up once, working together, without internet.

- 🧩 **One integration instead of several.** Alarm hubs, cameras, door phones, indoor monitors, recorders and managed switches share the same setup and the same style.
- ⚡ **Local and fast.** The hub pushes its events and the state is read about 4 times per second. If the internet goes down, your automations keep working.
- 🛡️ **A full alarm panel, not just sensors.** Arm and disarm by area with your own code, "Arm anyway?" when a door is open, and arming from automations that tells you whether it worked.
- 🎛️ **Settings without leaving Home Assistant.** Sensitivity, LEDs, sirens, delays, keypad, PIR camera… every change is confirmed by reading the device again.
- 🔍 **Finds your devices.** It searches the network, and you can add several at once, with their name and area.
- 🎯 **Shows what your device really has.** Entities are created from what each device reports, not from a fixed list.
- 🆕 **Tells you about new firmware**, even for devices without internet. You always decide.
- 🌎 **English and Spanish**, in the interface and in the manuals.

### How it compares
| | Usual approach: separate integrations | Dahua All-in-One |
|---|---|---|
| Alarm and video | One integration for the alarm and another for the cameras | ✅ Both in one |
| Managed switches with PoE | Rarely covered | ✅ Power, traffic and PoE restart per port |
| Connection | Local only, or cloud only | ✅ Local, with the cloud as an option for hubs and cameras |
| Alarm accessory settings | Usually changed in the manufacturer's app | ✅ From Home Assistant |
| PIR camera photos | In the manufacturer's app; sometimes also after an alarm | ✅ On request and after an alarm, saved in Home Assistant |
| Home Wi-Fi cameras without a web page | Often not supported | ✅ Tested with the DH-H3A |
| Recordings of the recorder | Sometimes | ✅ In *Media*, by camera and day, and a timeline card |
| Adding devices | Usually one at a time | ✅ Several at once |
| New firmware | At most, what the device itself reports | ✅ Checked on the Dahua website, device by device |

*Based on the public integrations we reviewed in December 2026; they may have changed since. Not included here yet: licence plates and face recognition.*

## Which connection to use
| | Local network (recommended) | DoLynk (cloud) |
|---|---|---|
| Needs | The hub's IP, user and password | A DoLynk Developer account with an approved product |
| Works without internet | Yes | No |
| Accessory state | About 4 reads per second | Every 60 seconds by default (configurable) |
| Hub events | Pushed by the hub | Polled every 2 seconds |
| Arm, disarm and change settings | Yes | Yes |
| PIR camera photos | Yes | Yes |
| Siren, capture and RF-HD test buttons | No | Yes |

Each connection is a separate entry and both can be used at the same time.

## Features
Common to both connections unless noted.
- **One entry per hub (DoLynk):** with the account already added, *Add hub* offers the other shared hubs without asking for the keys again, and each hub gets its own card under the integration (rename the entry to change the order).
- **Hubs are discovered automatically (DoLynk).** If a hub goes offline and comes back, the integration picks it up again by itself. Hubs that are no longer shared, and accessories that no longer exist, can be removed with the **Delete** button.
- **Accessories removed from the hub disappear by themselves (local connection).** Those without signal or battery are kept.
- **Updates through DoLynk without exposing Home Assistant:** accessory state (doors, tamper, online…) every **60 seconds** by default ([configurable](#dolynk-api-rate)) and hub messages (arming, alarms, SOS, tamper, power loss…) every **2 seconds**. Each message fires the event `dahua_alarm_event` and updates an **Events** entity, so you can use them as automation triggers. A door opened with the alarm disarmed sends no message, so it is seen on the next state read; for automations with doors, use the local connection.
- **Alarm panel per area** (only the areas created on the hub): arm away, arm home, disarm, and "Custom bypass" = forced away arming. A Home Assistant code is required to arm and disarm.
- **Alarm card with its own keypad, installed with the integration.** `custom:dahua-alarm-card` shows the whole house and each area, and says what is open before you arm. Three wrong codes lock disarming from Home Assistant: 1, 5, 10, 30 and 60 minutes, then completely until someone disarms from DMSS, the keyfob or the physical keypad. Arming always works ([details](docs/MANUAL-EN.md)).
- **Recordings timeline card, installed with the integration.** `custom:dahua-timeline-card` shows a whole day of a recorder camera as a bar: recorded, motion and artificial intelligence, each in its colour. Tap an event to watch from a few seconds before it, without interruptions ([details](docs/MANUAL-EN.md)).
- **"Arm anyway?" pop-up, installed with the integration.** When the hub rejects an arming made by a person, a pop-up with the reasons and Yes / No opens on every Home Assistant screen where that same user is signed in. **There is nothing to set up: no automation to create and no other component to install** ([details](#what-gets-installed)). For your own automations, the integration also fires `dahua_alarm_arm_rejected` (area, mode, reasons, user) and keeps the rejection for 2 minutes (after that it arms anyway, unless that option is off): `dahua_alarm.confirm_arm` arms anyway without asking for the code again and `dahua_alarm.cancel_arm` discards it. A later request (for example, disarming) cancels a pending rejection.
- **Arming from automations** (no user, e.g. a script or a voice assistant) can be forced automatically (option, enabled by default). The service `dahua_alarm.arm_with_confirmation` returns whether the area armed and why not (add `response_variable`). When it is called by an automation or script, the Home Assistant code can be omitted: arming opens nothing and the hub password is already stored in the options. **Disarming always requires the code.**
- **Hub:** battery, external power, Ethernet, Wi-Fi, mobile network and their signal, SIM card, tamper, "prevents arming" checks; settings such as global LED, heartbeat, power-loss delay and tamper behaviour.
- **Accessories:** door, alarm (or motion/smoke/water… by type), battery, temperature, tamper, online, signal, bypass mode, events.
- **Wired input of door detectors:** its own child device with a binary sensor and its settings (wiring NC/NO/pulse, input type, alarm type, keyswitch and pulse options).
- **Accessory settings from Home Assistant** (same options as DMSS): door detector, door detector Plus (contact, shock and tilt sensors), PIR (with sensitivity), PIR camera (photo resolution, photos per alarm, trigger interval…), key fob (SOS, operation mode, control permissions), LCD keypad (backlight, buzzer, arming beeps, arm without code, card reader, lock after wrong codes, Fire/Emergency/Medical buttons and their siren, control permissions) outdoor siren (LEDs, volume, alarm duration, external power check), intercom siren and panic button (operation mode, alarm type, LED brightness, accidental press prevention). An option is only created if the accessory reports it. The hub does not accept changes while an area is armed. Every change is confirmed by reading it back; through DoLynk they are sent one at a time per hub and resent once if the hub dropped them.
- **PIR camera photos:** *Take photo* button and a *Last photo* image, also refreshed when the camera triggers. Every photo is saved in the Home Assistant media folder (`media/dahua_alarm/<camera>/`): `ultima.jpg`, shown again after a restart, plus a dated copy (the last 50 are kept).
- **New firmware notice (local connections):** every 3 months the integration checks the Dahua website for each device and shows a notice when there is a newer version. It never installs anything. See [New firmware notice](#new-firmware-notice).
- **Main device first:** the accessories, channels and ports are shown under their hub, recorder or switch. The model, serial number and firmware of each accessory are in its **Model** sensor.
- **Diagnostics:** every device can download the raw data it reports (Download diagnostics), on both connections. Passwords, keys, serial numbers and IP addresses are hidden. Useful to report a new model.
- **New accessories without code changes:** see [Accessories that are not on the list](#accessories-that-are-not-on-the-list).
- **Translations:** English and Spanish.

## Local connection (recommended)
The integration talks to the hub **directly on the local network** (DHIP protocol, TCP port 5000), without DoLynk or internet. *Add integration* → **Dahua All-in-One** → **Search the network** or **By IP address**, then enter the hub's own user and password (the hub admin, not the DMSS or DoLynk account). Local entries are named "Dahua Alarm (Local) · <model> <serial>" and their entities carry "(Local)" in the name; cloud and local entries can run side by side.

What works locally (tested on DHI-ARC3000H-FW2 and DHI-ARC3800H-FW2, except where noted):
- **Live state, about 4 reads per second:** doors, alarm, tamper, online, battery, signal, temperature, bypass mode and the wired input of door detectors; one alarm panel per area. Each hub message triggers an immediate re-read. In tests a door change reached Home Assistant about 6 seconds before the cloud.
- **Live events:** the hub pushes every event (alarms, tamper, arming, network, power…). They fire the **Events** entity of the hub and of the accessory they belong to, usable as automation triggers.
- **Hub status:** Ethernet, Wi-Fi, mobile network, external power, SIM, tamper, battery, signals and the RF noise floor, plus every "prevents arming" check (16, more than the cloud reports).
- **Settings, read and write:** hub functions (global LED, attenuation, system check, power and network failure checks, cloud and receiving-centre checks, watchdog, maintenance mode, SIA reporting), heartbeat, power-loss delay and tamper behaviour; per-zone settings (siren on alarm, recording, 24 h, home/away modes and delays). Writes are confirmed by re-reading the hub, and DMSS shows them.
- **Arm and disarm:** same panel as through DoLynk (Home Assistant code, "Arm anyway?", forced arming). Set a code in the entry options; without it the panel is read only.
- **Accessory settings, read and write:** changed on the hub and confirmed by re-reading (tested on the ARC3800H; on the ARC3000H, reading is tested but writing accessory settings is not). Temperature limits are shown as sensors: they can only be changed from DMSS.
- **PIR camera photos:** downloaded straight from the hub, without internet (tested on the ARC3800H; about 7 seconds from the button to the photo). Photos taken from DMSS or DoLynk are also received.
- **Wired input as keyswitch or pulse** (mode, action, period, times and sensitivity): available since 0.27, not yet tested with a real cable.

**Triggered while disarmed:** a panic button, an SOS or a 24-hour zone sets the area panel to *Triggered* even if it is disarmed. It goes back when someone disarms or after 3 minutes.

**Restart during an alarm:** if Home Assistant restarts while an armed area is *Triggered*, the panel goes back to *Triggered* once Home Assistant has started, as long as the area is still armed in the same mode. If someone disarmed it meanwhile, it does not. Automations see the change again, so a notice may be sent twice. It only covers alarms that Home Assistant saw before restarting, not those that start while it is off nor a panic button with the area disarmed. Checked with a simulated hub, not yet with a real alarm.

Advanced: the service `dahua_alarm.local_query` (administrators only) calls a read function of a local device and returns the raw answer (passwords and keys hidden), useful to report a new model.

## Tested hardware
| Device | Model | Status |
|---|---|---|
| Alarm hub (AirShield) | DHI-ARC3000H-FW2 | ✅ Tested (local connection and DoLynk) |
| Alarm hub (AirShield) | DHI-ARC3000H-GW2 | ✅ Tested (DoLynk; on the local connection, reading only) |
| Alarm hub (AirShield) | DHI-ARC3800H-FW2 | ✅ Tested (local connection and DoLynk) |
| Door detector (with wired input) | ARD323-W2 | ✅ Tested |
| PIR motion detector | ARD1233-W2 | ✅ Tested |
| Key fob | ARA24-W2 | ✅ Tested (on the local connection, it tells which key was pressed) |
| Outdoor siren | ARA13-W2 | ✅ Tested |
| Door detector Plus (shock and tilt) | ARD324-W2 | ✅ Tested |
| PIR camera | ARD1731-W2 | ✅ Tested |
| LCD keypad | ARK30C-RW2 | ✅ Tested |
| Panic button | ARD821-W2 | ✅ Tested |
| Intercom siren (ARC3800H only) | ARA14-W2 | ✅ Tested, except the intercom audio, which is not available from Home Assistant |

**Any other hub or accessory is untested.** If you try one, tell us how it went: see [If a device does not work as expected](#if-a-device-does-not-work-as-expected).

### Accessories that are not on the list
- **Local connection:** the integration reads what the accessory declares (detection zone, door contact, thermometer, siren, keypad…) and creates the matching sensors and settings, even if its type is unknown. This has only been checked with simulated accessories.
- **DoLynk:** sensors work the same way for any type, but each type has its own interface to change settings. Those of the dual-technology detector (ARD2231), glass break (ARD512), water leak (ARD912), input modules (ARM310, ARM320), double panic button (ARD822) and indoor siren (ARA12) are included from the DoLynk documentation and **have not been tested with real devices**.
- **Not supported yet:** relays, wall switches, smart plugs, repeaters and the outdoor PIR camera. They may show basic sensors, but cannot be controlled.

### Cameras
The integration can also add a Dahua camera, as a separate entry (local network or DoLynk). Tested with the **DH-H3A** (photo, pan and tilt, saved positions, detections and settings) and, on the local network, with the wired **DH-IPC-HDW1439VP-A-IL**, **DH-IPC-HDW1239T1P-LED-S5** and **DH-IPC-HFW1239S1P-A-LED-S5** (detections, settings, image, day/night and its white, infrared or smart lighting) and the Wi-Fi **DH-P3F-PV** and, reading only, **DH-P3D-3F-PV** (two lenses: each one has its own video and photo). Only what the camera itself reports is offered: a camera without a siren or lights does not show them. Live video needs the local connection.

**White light:** turning it on switches the camera to white lighting; turning it off puts back the lighting it had before.

**Sound (local network):** microphone volume, microphone noise filter and, on cameras with a speaker, speaker volume. Cameras that declare having no microphone do not show these controls.

**Video, audio, time and restart**, for cameras added directly (tested with the **DH-H3A** and the **DH-P3F-PV**): resolution, frame rate, bitrate and its control (CBR/VBR) for both videos, audio format, automatic time (NTP) with its server and time zone, and a scheduled restart.

Use a user that can change the configuration (for example, the camera admin): with a view-only user you see the video and the detections, but the settings are rejected.

### Door phones, indoor monitors and recorders
**Door phone** (tested with the **DHI-VTO2211G-WP**): live video, doorbell, call status (ringing, answered, missed), *Open door*, *End call*, speaker and microphone volume, call sound, image and day/night. *Open door* works the relay of the door phone. Also its door settings: door sensor, alarm for a door left open (and after how many seconds), forced door, duress opening, and how long the door stays unlocked.

**Indoor monitor** (tested with the **VTH5221D-S2**): do not disturb, ring, call and alarm volume, and screen brightness, timeout and always-on.

- **PTZ domes with optical zoom** (tested with the **DH-SD49225DB-HNY**, 25x): zoom as a number and with buttons, focus, diagonal moves (disabled by default), movement speed, starting and stopping scans, patterns and tours, where the camera is pointing, and whether it returns to its task when idle. The action `dahua_alarm.ptz_goto` points it to an exact angle and zoom, for automations. Moving the camera stops its patrol: if *Return to its task when idle* is on, it resumes on its own after the time set in the camera. Not available through a recorder: add the camera directly.

**Recorder** (tested with the **DHI-NVR2108HS-I2** and, reading only, the **DHI-NVR4232-4KS2/L** with 28 cameras, the **DH-XVR5108HS-I3** with analog and network cameras, the **DH-XVR1B04H-I** without cameras and, among old recorders, a 2014-firmware **DVR5104HE**; see the manual for its user settings): disk state, size and usage, processor and memory, how many cameras are connected and recording, and since when there are recordings. Its alerts (no disk, disk failure, low space, network down, IP conflict, failed logins) can be turned on or off, each with its buzzer, and the days to keep and overwriting can be changed. So can the scheduled restart (day and hour) and whether its cameras are switched to H.265. On an XVR, the buttons that move analog cameras are created disabled: the recorder offers them for every camera, even those that do not move.
- **Large recorders:** channels, video and status appear in a few seconds. The settings of each camera are read afterwards, little by little, so as not to load the recorder: the first time, with 28 cameras, it took about 5 minutes. They are then saved. A setting changed outside Home Assistant can take a while to show up: the slower the recorder, the longer (over 20 minutes with that one).
- **Each channel is a device** ("Channel 5 · Garage"): connected, recording, recording mode (automatic, always, off), live video and the settings the recorder gives for that camera. If the same camera is already added directly, only the first three are enabled; the others can be enabled in Home Assistant.
- **Smart rules** (line crossing, intrusion…) drawn on the recorder: each one has a switch and its own sensor, named after the rule, so each crossing can trigger its own automation. The rules are drawn on the recorder's web page or screen. A rule renamed on the recorder is renamed in Home Assistant.
- **Channel name:** it can be changed from Home Assistant and is saved in the recorder. Channels are shown under the recorder.
- **Recordings:** *Media* → **Dahua** → camera → day → video, with the reason (motion, person…) when the recorder reports it. H.265 recordings only play in browsers that support that format. Home Assistant's player may skip the first few seconds.

**Two-way audio** (tested with the **DH-H3A** and the **DH-P3F-PV**, added directly on the local network): open the camera's live video and press *Start talking*. It takes a bit over a second to be heard. It needs:
- Home Assistant 2026.11 or later, with the two-way audio option turned on in *Settings → System → Labs*, and its built-in video server (go2rtc).
- The page open over HTTPS (or on the same computer, as `localhost`): browsers do not give access to the microphone otherwise.
- The camera's **Main video format** set to **H.264**. It can be changed from Home Assistant. In H.265 the button does not appear. If the camera goes back to H.265 by itself, the recorder is doing it: turn off **Switch cameras to H.265** on the recorder (some devices call it H.265 auto switch). If the recorder is in Home Assistant, a notice appears when you choose H.264.

Only one app at a time can talk through the camera. It is not available on recorder channels or the hub's intercom siren.

**Talking through the door phone:** it has its own camera, called **Talk**, with the same requirements. It is separate so that watching the normal camera does not keep the door phone busy: the voice channel is open only while the *Talk* camera is open. It does not open the door or answer a call. If you change the video format of the door phone, reload the integration.

**The door phone pop-up:** when someone rings, it shows over whatever is on screen, with the picture and the buttons **Answer**, **Hang up** and **Open door**. It installs itself and starts turned off everywhere. Set it up in **Door phone**, in the sidebar, which only administrators see:
- **Users:** who gets the alert and who can open the door. At first, administrators only. ⚠️ Permission to open applies across Home Assistant, including the *Open door* button, dashboards and scripts: if someone else was already using it, allow them here. Talking through the *Talk* camera and the *End call* button need **Gets the alert**. Automations can always open and hang up.
- **Devices:** every browser or app is added to the list when it opens Home Assistant. Name it and tick **Shows the alert** where you want it. On a phone that already uses DMSS it is best left off. If the browser data is cleared, it shows up as a new one.
- **Test on this device:** shows the pop-up without ringing the door phone.
- **Call log:** who answered, hung up or opened from Home Assistant, and on which device. Calls taken with DMSS or the indoor monitor appear as "outside Home Assistant".

*Answer* turns the microphone on, closes the alert on the other devices and silences the indoor monitor and the phones. *Hang up* ends the call everywhere. The ✕ closes the alert on that device only. Talking needs the same as the *Talk* camera, plus opening Home Assistant over https (or on the same machine); otherwise you can see and listen.

**With Home Assistant minimised** you get a system notification: accept the permission the browser asks for the first time; it also needs https. It does not alert with the browser closed. If Chrome's Memory Saver is on, add your Home Assistant address to the sites that are always active.

### Finding devices
- **Automatic:** when Home Assistant starts, the integration searches the network for new Dahua devices and offers them under *Discovered*. A device that connects later is offered when Home Assistant sees it (by its MAC address, or through a router integration such as UniFi). Only devices this integration can handle are offered: alarm hubs, cameras, door phones, indoor monitors, recorders and managed switches, but not devices already added to another integration.
- **On request:** *Add integration* → **Dahua All-in-One** → **Search the network** lists every device found. It first asks which network to search: leave it empty for the one Home Assistant is on, or enter any IP address of another network (VLAN), one network at a time. Tick several to add them together when they share the same user and password (switches are listed apart, because they only ask for a password); one screen then lets you name each one and choose its area. If one fails, the others are still added. Home Assistant shows its own final screen with the last device only: it is already filled in, just press *Finish*.
- **If the search does not find it, enter its IP address:** *Add integration* → **Dahua All-in-One** → **By IP address**. The integration asks the device what it is. Some devices do not answer the search.
- If a device that was already added changes its IP address, the entry is updated, unless something still answers at the old address.

### Managed switches
*Add integration* → **Dahua All-in-One** → **By IP address** (or **Search the network**), then enter the password of its web page (user `admin`). Tested with the **DH-CS4010-8ET-110**; other models may work but are untested. It reads the switch every 15 seconds.
- **Each port is a device** ("Port 6") with an editable *Connected device* name, stored in the switch itself (up to 16 letters, numbers, spaces or `_`), plus: connected, link speed, traffic from and to the device, blocked by loop and, on PoE ports, power.
- **PoE per port:** on/off, *Restart PoE* (cuts it for 8 seconds, to restart a frozen camera) and the switch's own PoE watchdog. Ports without PoE offer no control that could cut them.
- **Switch:** PoE used and remaining, last restart, restart button, and whether port mirroring is active, with a button to remove it.
- The switch allows few simultaneous sessions and locks its user after several wrong passwords: the integration uses a single session and never keeps retrying a rejected password.
- If Home Assistant reaches the network through a device powered by the switch, do not turn off that port: it could not turn it back on.

## New firmware notice
For devices on the local network (hubs and their accessories, cameras, door phones, indoor monitors, recorders and switches). It does not cover DoLynk entries or cameras seen only through a recorder.
- **Where it looks:** the public download center of Dahua, by model. It needs Home Assistant to have internet; the devices themselves do not. DMSS may say a device is up to date when a newer version is already published.
- **When:** every 3 months by default. **Configure**, in any local entry, lets you choose 3, 6 or 12 months or never; it is one setting for every device. The action `dahua_alarm.check_firmware` (administrators only) searches right away and returns the result for each device.
- **The notice:** a single one in *Settings → Repairs*, plus a notification, with the installed and the published version of each device and a link to the official file. Tick the devices to ignore: they appear again after the chosen period, or earlier if another version is published. When a device is updated, its notice clears by itself.
- **If a device is not found** on the website, the result is `unknown`, never "up to date". When the exact file for the hardware cannot be confirmed, the notice says so.
- **It never installs anything.** Update from DMSS or, for a switch, from its web page.

> **You update at your own risk.** A power cut, a failure or the wrong file can leave a device unusable. Neither this integration nor its author is responsible for any damage.

## If a device does not work as expected
If a device cannot be added, does not show something it should, or a setting does not respond, open an *issue* at <https://github.com/Guillermo011276/dahua-alarm-ha/issues> with:
- **Model**, as printed on the label, and **firmware version**.
- **Connection:** local network or DoLynk, and the versions of the integration and of Home Assistant.
- **What happens** and what you expected. If it also happens or works in DMSS, say so.
- **Diagnostics file.** On the device's page in Home Assistant, ⋮ menu → **Download diagnostics**. For a hub it can take up to two minutes.
- If the device could not even be added, there is no diagnostics file: copy the **error message** instead.

**Do not post serial numbers, passwords, QR codes or public IP addresses.** The serial number is not needed: the model and the firmware are what identify a device, and the serial number could help someone try to reach yours. The diagnostics file hides passwords, keys, serial numbers and IP addresses, but it may include the names you gave to your devices: review it before posting it.

With that information we can look into the device and add or correct it. Some cases depend on information that only Dahua has, so we cannot promise a date or that every model will work.

## Detection while disarmed
Some detectors only report a detection while the alarm is **armed**; with the alarm disarmed they send nothing to the hub, so Home Assistant cannot see it either. This is how the devices behaved **with the firmware they had when they were tested** (December 2026); another firmware version may behave differently.

| Device | Model | Firmware tested | Disarmed | Armed |
|---|---|---|---|---|
| PIR motion detector | ARD1233-W2 | V1.000.0000002.0.R.20230203 | ❌ No motion reported | ✅ Motion reported |
| PIR camera | ARD1731-W2 | V1.000.0000004.0.R.20240817 (ARC3000H) | ❌ No motion and no automatic photo | ✅ Triggered + `AlarmLocal` event + automatic photo about 3 s later |
| PIR camera | ARD1731-W2 | V1.000.0000010.0.R.261010 (ARC3800H) | ❌ No motion reported | Not tested |
| Door detector Plus · shock | ARD324-W2 | V1.000.0000000.1.R.20230517 | ❌ Nothing reported | ✅ Alarm + `ShockAlarm` event |
| Door detector Plus · tilt | ARD324-W2 | V1.000.0000000.1.R.20230517 | ❌ Nothing reported | ✅ Alarm + `TiltAlarm` event |
| Door contact (open/closed) | ARD323-W2, ARD324-W2 | see above | ✅ Reported (state only, no hub message) | ✅ Reported |
| Panic button | ARD821-W2 | V1.000.0000000.0.R.20211230 | ✅ Alarm + `RCEmergencyCall` event | ✅ Triggered + alarm + `RCEmergencyCall` event |

The panic button event is `RCEmergencyCall` through DoLynk and `AlarmLocal` on the local connection.

*Tilt:* the detector must stay tilted beyond the configured angle for longer than the configured tilt delay. In our test, a 1-second delay triggered reliably.

## Requirements
- Home Assistant 2026.8 or newer (OS, Supervised or Container).
- **Local connection:** the hub reachable from Home Assistant (TCP port 5000) and the hub's own user and password. Nothing else.

Only for DoLynk:
- A [DoLynk Developer](https://open.dolynkcloud.com) account with an **Open IoT** product subscribed to **Open Application**, **Alarm Hub** and **Universal**.
- The hub linked to DMSS and shared with the product (Open Application sharing link or QR, opened with the DMSS account that owns the hub).

## DoLynk credentials
Asked when the integration is added; they are stored by Home Assistant, never in the code.
- **Access Key** and **Secret Access Key** of the product (Product Management → Product Overview → AK/SK Info → Verify). The account "Primary AccessKey" does not work.
- **Product ID**.
- **Region**: Frankfurt, Oregon or Singapore.

## Options
Integration card → **Configure**.

**Local entry:** IP, port, user and new password (empty keeps the current one), Home Assistant code to arm and disarm, and the three arming options below. Every local entry also has *Check for new firmware (all devices)*.

**DoLynk entry:**
- Polling interval: how often the state is read, 60 seconds by default (1 to 3600).
- Hub serial numbers (optional; if set, only those hubs are used).
- Hub password (needed to arm and disarm) and Home Assistant code.
- Force arming (ignore open zones), force arming when an automation arms, and arm anyway if nobody answers the pop-up (on by default).

## Installation
**Marketplace (recommended; tested with Home Assistant 2026.12):**
1. Open the **Marketplace** and choose **Add from link**.
2. Paste `https://github.com/Guillermo011276/dahua-alarm-ha` and add it. The first time, Home Assistant asks you to connect a GitHub account: it shows a code to enter on GitHub. This is needed for anything that is not in the Marketplace list yet.
3. Search for **Dahua All-in-One**, install it and restart Home Assistant.

**HACS (older versions):** add the same address as a custom repository, category *Integration*, install **Dahua All-in-One** and restart Home Assistant.

**Manual:** copy `custom_components/dahua_alarm/` (including the `local/` folder) into the `custom_components/` folder of Home Assistant and restart (code changes always need a restart; reloading the integration is not enough).

Then: Settings → Devices & services → Add integration → **Dahua All-in-One** → choose the connection. If the saved password or key is rejected later, Home Assistant asks for the new one and keeps every entity and setting.

### What gets installed
Besides the devices and their entities, the integration adds one thing to the Home Assistant screens:
- **The "Arm anyway?" pop-up.** It is part of the integration, so it is **not** in the automations list. It only appears when the hub rejects an arming made by a person, only to that user, and stays for 2 minutes. **If nobody answers, the alarm arms anyway** and a notification says what was open; to change this, turn off *Arm anyway if nobody answers* in **Configure**. If an automation arms, nobody is asked (see *Force arming when an automation arms* in **Configure**).
- After installing or updating, **reload the page (or close and reopen the app) once** on each screen so it picks up the pop-up.
- If you had created the "Arm anyway?" automation from an earlier example (browser_mod), **delete it**: otherwise you will see two pop-ups.

No automations are created for you. The ones in `docs/examples/automations.yaml` are optional.

## Examples
- `docs/examples/automations.yaml` (optional): a notice when the keypad locks after wrong codes and a safety-net reload.
- `dashboard/gisystem_dashboard.yaml`: a panel with every area plus a "Whole house" panel that arms or disarms all areas with a keypad.

## DoLynk API rate
Dahua recommends polling accessory status no faster than every 60 seconds, and that is the default. You can change it in the entry options (**Configure → DoLynk polling interval**), from 1 to 3600 seconds: a lower value updates faster, but DoLynk may reject or limit the requests. Hub messages (alarms, arming, SOS, tamper…) are read separately every 2 seconds and do not depend on this setting.

## Testing the API without Home Assistant
```bash
DOLYNK_SECRET_KEY='...' python3 tools/test_api.py --region frankfurt --product-id ID --access-key AK
```
Without `DOLYNK_SECRET_KEY` the script asks for the key without echoing it.

## Development notes
- Technical log (Spanish): `docs/REGISTRO-DESARROLLO.md`.
- `catalog.py` is the single table that says what each accessory is. Locally, a new type needs nothing if it declares its features; otherwise, one line in `KINDS`. For DoLynk, its endpoint goes in `SET_ACCESSORY_PATHS` and, if its type is not documented, its model in `MODEL_FAMILIES`.
- In DoLynk, each accessory type has its own configuration endpoint and only accepts its own fields and values. Check a new endpoint in DoLynk → Tools → API Debug with the current values before writing to it. Error details come in `accessoryInfoSetFails[].failMsg`.

## Support the project
This integration is free and developed independently. If it is useful to you, there are several ways to help it keep going:

- ❤️ **Donate** through [GitHub Sponsors](https://github.com/sponsors/Guillermo011276), once or monthly, any amount. It helps cover the time spent on development, fixes and support.
- ⭐ **Star the repository.** It is free and helps other people find it.
- 🐞 **Tell us how it works with your device**, especially if it is not on the tested list: see [If a device does not work as expected](#if-a-device-does-not-work-as-expected).

Donating is optional: every feature is available to everyone. Thank you!

## Security
- The local protocol does not encrypt the hub password when arming. Keep hubs and cameras on a separate network and do not reuse that password.
- Never commit Access Key, Secret Access Key, tokens, hub passwords or screenshots with real data.

## License
Apache 2.0. See the [LICENSE](LICENSE) file.
