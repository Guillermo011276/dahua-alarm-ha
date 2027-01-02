<p align="center"><img src="../custom_components/dahua_alarm/brand/icon@2x.png" width="140" alt="Dahua All-in-One icon"></p>

# Manual · Dahua All-in-One for Home Assistant

Unofficial integration for Dahua equipment: AirShield alarm hubs, cameras, door phones, indoor monitors, recorders and managed switches. It connects **directly on the local network** (recommended) or through the DoLynk cloud. It is not a Dahua product and Dahua does not support it. Version 0.60.0b1 (public beta): do not rely on it as the only way to control your alarm and, after arming or disarming, check that every area changed.

## 1. Which connection to choose

| | Local network (recommended) | DoLynk (cloud) |
|---|---|---|
| Needs | The hub's IP, user and password | A DoLynk Developer account with an approved product |
| Works without internet | Yes | No |
| Accessory state | About 4 reads per second | Every 60 seconds by default (can be changed) |
| Hub events | Pushed by the hub instantly | Polled every 2 seconds |
| Arm, disarm and change settings | Yes | Yes |
| PIR camera photos | Yes | Yes |
| Siren, capture and RF-HD test buttons | No | Yes |

Each connection is a separate entry and both can be used at the same time.

## 2. Tested devices

| Device | Model | Status |
|---|---|---|
| Alarm hub (AirShield) | DHI-ARC3000H-FW2 | ✅ Tested (local and DoLynk) |
| Alarm hub (AirShield) | DHI-ARC3000H-GW2 | ✅ Tested (DoLynk; on the local connection, reading only) |
| Alarm hub (AirShield) | DHI-ARC3800H-FW2 | ✅ Tested (local and DoLynk) |
| Door detector (with wired input) | ARD323-W2 | ✅ Tested |
| Door detector Plus (shock and tilt) | ARD324-W2 | ✅ Tested |
| PIR motion detector | ARD1233-W2 | ✅ Tested |
| PIR camera | ARD1731-W2 | ✅ Tested |
| Key fob | ARA24-W2 | ✅ Tested |
| LCD keypad | ARK30C-RW2 | ✅ Tested |
| Panic button | ARD821-W2 | ✅ Tested |
| Outdoor siren | ARA13-W2 | ✅ Tested |
| Intercom siren (ARC3800H only) | ARA14-W2 | ✅ Tested, except the intercom audio, which is not available from Home Assistant |

**Any other hub or accessory is untested.** If you try another model, or something does not work, tell us: section 11 says what to send.

### 2.1 Devices that are not on the list
- **Local network:** the integration reads what the device declares (detection zone, door contact, thermometer, siren, keypad…) and creates the matching sensors and settings, even if it does not know the type. So far this has only been checked with simulated devices.
- **DoLynk:** sensors appear the same way, but each type has its own interface to change settings. Those of the dual-technology detector (ARD2231), glass break (ARD512), water leak (ARD912), input modules (ARM310 and ARM320), double panic button (ARD822) and indoor siren (ARA12) were added from the documentation, **without testing them on real devices**.
- **Not supported yet:** relays, wall switches, smart plugs, repeaters and the outdoor PIR camera. They may show basic data, but cannot be controlled.

### 2.2 Cameras
A Dahua camera can also be added, as a separate entry (local network or DoLynk). Tested with the **DH-H3A** (photo, pan and tilt, saved positions, detections and settings) and, on the local network, with the wired **DH-IPC-HDW1439VP-A-IL**, **DH-IPC-HDW1239T1P-LED-S5** and **DH-IPC-HFW1239S1P-A-LED-S5** (detections, settings, image, day/night and its white, infrared or smart lighting) and the Wi-Fi **DH-P3F-PV** and, reading only, **DH-P3D-3F-PV** (two lenses: each one has its own video and photo). Only what the camera itself reports is offered: a camera without a siren or lights does not show them. Live video needs the local connection.

**White light:** turning it on switches the camera to white lighting; turning it off puts back the lighting it had before.

**Sound (local network):** microphone volume, microphone noise filter and, on cameras with a speaker, speaker volume. Cameras that declare having no microphone do not show these controls.

**Video, audio, time and restart (local network, camera added directly):** settings that used to need ConfigTool or the camera's web page. For a camera seen through a recorder, add it directly.
- **Resolution** of the main and the low resolution video, among those the camera declares. The camera may adjust the bitrate by itself when it changes, and not restore it when you go back: check it afterwards.
- **Frame rate** and **bitrate** of the main and the low resolution video, with the **bitrate control**: constant (CBR) or variable (VBR, where the bitrate is the maximum). A higher bitrate looks better and uses more disk and network. If the camera does not support the value and sets another one, it tells you which. The limits depend on the camera and its resolution: at 15 frames per second, the DH-H3A takes 1536 to 4096 kbit/s at 2304x1296, and the DH-P3F-PV up to 3584 at 1280x720. When the frame rate goes up, some cameras also raise the bitrate and do not lower it afterwards. The video may drop for a moment when these change.
- **Audio format:** AAC, G.711A, G.711Mu or PCM, as declared by the camera. It applies to both videos and also sets the sampling rate.
- **Automatic time (NTP):** the camera gets the time from the internet or from the **Time server** you enter (it must be able to reach it). When turned on, it takes Home Assistant's time zone; you can change it afterwards in **Time zone**. Daylight saving time, if your country uses it, is set on the camera.
- **Scheduled restart:** never, every day or one day of the week, with hour and minute. There is no video or detection while it restarts.


Use a user that can change the configuration (for example, the camera admin): with a view-only user you see the video and the detections, but the settings are rejected.

**Door phone** (tested with the **DHI-VTO2211G-WP**): live video, doorbell, call status (ringing, answered, missed), *Open door*, *End call*, speaker and microphone volume, call sound, image and day/night. *Open door* works the relay of the door phone. Also its door settings: door sensor, alarm for a door left open (and after how many seconds), forced door, duress opening, and how long the door stays unlocked.

**Indoor monitor** (tested with the **VTH5221D-S2**): do not disturb, ring, call and alarm volume, and screen brightness, timeout and always-on.

- **PTZ domes with optical zoom** (tested with the **DH-SD49225DB-HNY**, 25x): zoom as a number and with buttons, focus, diagonal moves (disabled by default), movement speed, starting and stopping scans, patterns and tours, where the camera is pointing, and whether it returns to its task when idle. The action `dahua_alarm.ptz_goto` points it to an exact angle and zoom, for automations. Moving the camera stops its patrol: if *Return to its task when idle* is on, it resumes on its own after the time set in the camera. Not available through a recorder: add the camera directly.

**Recorder** (tested with the **DHI-NVR2108HS-I2** and, reading only, the **DHI-NVR4232-4KS2/L** with 28 cameras, the **DH-XVR5108HS-I3** with analog and network cameras, the **DH-XVR1B04H-I** without cameras and, among old recorders, the **DVR5104HE**): disk state, size and usage, processor and memory, how many cameras are connected and recording, and since when there are recordings. Its alerts (no disk, disk failure, low space, network down, IP conflict, failed logins) can be turned on or off, each with its buzzer, and the days to keep and overwriting can be changed. So can the **scheduled restart** (never, every day or one day of the week, and at what hour; it does not record while restarting) and whether its cameras are switched to H.265 (it uses less disk, but not every browser plays it). On an XVR, the buttons that move analog cameras are created disabled: the recorder offers them for every camera, even those that do not move.
- **Large recorders:** channels, video and status appear in a few seconds. The settings of each camera are read afterwards, little by little, so as not to load the recorder: the first time, with 28 cameras, it took about 5 minutes. They are then saved. A setting changed outside Home Assistant can take a while to show up: the slower the recorder, the longer (over 20 minutes with that one).
- **Each channel is a device** ("Channel 5 · Garage"): connected, recording, recording mode (automatic, always, off), live video and the settings the recorder gives for that camera. If the same camera is already added directly, only the first three are enabled; the others can be enabled in Home Assistant.
- **Smart rules** (line crossing, intrusion…) drawn on the recorder: each one has a switch and its own sensor, named after the rule, so each crossing can trigger its own automation. The rules are drawn on the recorder's web page or screen. If you rename a rule on the recorder, Home Assistant picks up the new name by itself. The factory rule "Full screen" is disabled while it is off on the recorder.
- **Channel name:** it can be changed from Home Assistant and is saved in the recorder. Channels are shown under the recorder.
- **Recordings:** *Media* → **Dahua** → camera → day → video, with the reason (motion, person…) when the recorder reports it. H.265 recordings only play in browsers that support that format. Home Assistant's player may skip the first few seconds: to see an exact moment, use the recordings card (9.0.1).

**Old recorders** (tested with a DVR5104HE, 3.200 firmware from 2014): added the same way, by search or by IP. First, in the recorder's own menu:

- Create a user for Home Assistant and mark it as **"Reusable"** (shared). Otherwise it allows a single connection and rejects live video. Users that only work on the device itself, such as 888888, cannot log in over the network.
- Use a password you do not use anywhere else: when asked for video, these devices only accept it unencrypted.
- Set the date correctly: recordings are searched by day. If it is lost on power cuts, turn on **"Keep on time with Home Assistant"** on the recorder's device. It corrects the clock right away, every hour and after an outage. It is off by default, and not needed if the recorder already gets the time from the internet (NTP).

They do not report the disk, the processor or which channels have a camera. Motion is reported when it starts, not when it ends: the sensor turns off after 15 seconds.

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

### 2.3 Managed switches
**Add integration → Dahua All-in-One → By IP address** (or **Search the network**), with the password of its web page (user `admin`). Tested with the **DH-CS4010-8ET-110**; other models may work but are untested.
- **Each port is a device** ("Port 6") with the **Connected device** field, which is edited from Home Assistant and stored in the switch (up to 16 letters, numbers, spaces or `_`; accents are removed). It also shows: connected, speed, traffic from and to the device, blocked by loop and, with PoE, power.
- **PoE per port:** on or off, **Restart PoE** (cuts it for 8 seconds, to restart a frozen camera) and the switch's own watchdog. Ports without PoE have no control that could cut them.
- **Switch:** PoE power used and remaining, last restart, a restart button, and whether port mirroring is active, with a button to remove it.
- The switch allows few sessions at once and locks its user after several wrong passwords. If it reports no free sessions, close its web page.
- If Home Assistant reaches the network through a device powered by the switch, do not turn off that port: it could not turn it back on.

### 2.4 Finding devices
- **Automatic:** when Home Assistant starts, the integration searches the network for new Dahua devices and offers them under **Settings → Devices & services → Discovered**. A device that connects later is offered when Home Assistant sees it (by its MAC address, or through a router integration such as UniFi). Only devices this integration can handle are offered: alarm hubs, cameras, door phones, indoor monitors, recorders and managed switches, but not devices already added to another integration.
- **On request:** *Add integration* → **Dahua All-in-One** → **Search the network** lists every device found. It first asks which network to search: leave it empty for the one Home Assistant is on, or enter any IP address of another network (VLAN), one network at a time. Tick several to add them together when they share the same user and password (switches are listed apart, because they only ask for a password); one screen then lets you name each one and choose its area. If one fails, the others are still added. Home Assistant shows its own final screen with the last device only: it is already filled in, just press *Finish*.
- **If the search does not find it, enter its IP address:** *Add integration* → **Dahua All-in-One** → **By IP address**. The integration asks the device what it is. Some devices do not answer the search.
- If a device that was already added changes its IP address, it is updated on its own, unless something still answers at the old address.

## 3. Install the integration
You need Home Assistant 2026.8 or newer.

- **Marketplace / HACS:** choose **Add from link** (in HACS, *Custom repositories*, category **Integration**), paste `https://github.com/Guillermo011276/dahua-alarm-ha`, install **Dahua All-in-One** and restart Home Assistant.
- **Manual:** copy the whole `custom_components/dahua_alarm/` folder, including its subfolders, into `custom_components/` and restart. See `docs/INSTALLATION.md`.

## 4. Connect on the local network
1. **Settings → Devices & services → Add integration → Dahua All-in-One → Search the network**, or **By IP address** if it does not appear.
2. Enter the **hub's own user and password** (the hub admin, not the DMSS or DoLynk account).
3. In the new entry, open **Configure** and set a **Home Assistant code**. Without a code the panel is read-only.

The entry is named "Dahua Alarm (Local) · <model> <serial number>" and its entities carry "(Local)" in the name. A fixed IP for the hub is recommended.

| Problem | What to check |
|---|---|
| The device rejected the user or password | Use the hub's own credentials. After several failed attempts the hub locks the user for a few minutes. |
| Could not connect | The IP, the port, and that Home Assistant can reach the hub's network (firewall, VLAN). |

## 5. Connect through DoLynk

### 5.1 Prepare DoLynk
1. Sign up at **[DoLynk Developer](https://open.dolynkcloud.com)** and complete the account verification (**Verify Now**).
2. **Overview → Create Now**, **Open IoT** tab (not Open ARC). Enter a name and a description.
3. **Select Service Package** → subscribe to **Open Application**, **Alarm Hub** and **Universal**.
4. In the product page, **Open Application** section → **Apply for Operational Services**. The name can have up to 16 characters. Upload a logo and 1 to 3 screenshots **without customer data** (addresses, cameras). Wait for the approval (up to 24 h).
5. **Product Overview → AK/SK Info → Verify** (asks for the DoLynk password). Copy the **product's Access Key** and **Secret Access Key**, and write down the **Product ID**.
   - ⚠️ The account "Primary AccessKey" **does not work**.
   - **Refresh** creates a new Secret and invalidates the previous one: use it only if the Secret was exposed.
6. Keep the keys in your password manager. Never paste them in chats, documents or screenshots.

### 5.2 Share the hub with the product
1. In **Product Overview → Open Application**, open the sharing **link** (or QR).
2. Sign in with the **DMSS account that owns the hub**, choose the hub and accept.
3. If it says the user does not exist, you are using another DMSS account (watch the browser's autofill).
4. To **stop sharing** a hub, use the same screen.

### 5.3 Add it to Home Assistant
**Add integration → Dahua All-in-One → Through DoLynk (cloud)** and enter Access Key, Secret Access Key, Product ID and region (Frankfurt, Oregon or Singapore: the one in "Sub Domain Name Called By API"). To add another hub of the same account, add the integration again: it does not ask for the keys.

In **Configure**, enter the **hub password** and the **Home Assistant code**; both are needed to arm and disarm.

| Problem | What to check |
|---|---|
| Credentials rejected | Use the **product** keys (not the Primary ones), complete and without spaces. |
| "Already being configured" | Restart Home Assistant and try again. |
| The hub does not appear | It must be shared (5.2). It can take up to 2 minutes. |

## 6. Options
Integration card → **Configure**:
- **Both connections:** Home Assistant code, force arming with open zones, and force it when an automation arms (enabled by default).
- **Local:** IP, port, user and new password (empty keeps the current one).
- **Check for new firmware (all devices):** shown in every local entry, but it is a single setting for the whole integration (section 10.1).
- **DoLynk:** hub password, **polling interval** (60 seconds suggested, from 1 to 3600) and, optionally, the serial numbers of the hubs to use.

If a saved password or key stops working, Home Assistant asks for the new one and keeps entities and settings.

## 7. What appears in Home Assistant
- **Hub:** one alarm panel per area; battery, external power, Ethernet, Wi-Fi, mobile network and their signal, SIM card, tamper and the "Prevents arming" checks. Settings: LED, heartbeat, power-loss delay, tamper and other functions. The local connection has more checks and functions and, on the ARC3800H, also the sound, voice messages and volume of its speaker.
- **Accessories:** door, alarm (or motion, smoke, water… by type), battery, temperature, tamper (Closed/Open), online, signal (in bars), bypass mode and **Events**.
- **Key fob (local connection):** the **Key pressed** event tells which key was pressed (arm away, arm home, disarm, SOS), to use it in automations. It is also reported when the hub rejects the arming. The hub sends nothing if you press disarm when it is already disarmed.
- **Wired input of the detector:** its own device. The hub does not report the DMSS name: rename it in Home Assistant. Keyswitch and pulse settings on the local connection have not been tested with a cable yet.
- **Accessory settings:** the same ones as DMSS for the tested devices. Only those the device reports are shown.
- Names in Spanish or English, following the Home Assistant language.

### 7.1 When changing a setting
- The hub does not accept changes while an area is armed.
- Every change is confirmed by reading the device again. In tests it took less than 1 second locally and about 9 through DoLynk; DMSS can take about 30 seconds to show it.
- On the local connection, changing accessory settings was tested on the ARC3800H, not yet on the ARC3000H. Temperature limits are shown as sensors: they can only be changed from DMSS.
- **Plus tilt:** angles of 5, 10, 15, 20 or 25° and delays from 1 to 60 seconds.
- **PIR camera:** the interval between triggers can be 10, 30, 60 or 120 seconds.

### 7.2 PIR camera photos
With **Snapshots on request** above 1, the camera sends a short video instead of a photo: on the local connection, Home Assistant keeps the video next to the photos (Media → dahua_alarm) and shows its last frame as **Last snapshot** (tested on the ARC3800H with 3 photos).

The **Take snapshot** button refreshes the **Last snapshot** image, at most once every 30 seconds. On the local connection the photo is downloaded straight from the hub, without internet, in about 7 seconds (tested on the ARC3800H); photos requested from DMSS or DoLynk are received too. Through DoLynk a photo is also taken when the camera triggers; on the local connection, photos with the alarm armed have not been tested yet. Photos are kept in **Media → dahua_alarm**: the last one plus 50 with date and time. Each photo uses battery.

## 8. Speed
- **Local:** about 4 reads per second, and each hub message triggers an immediate read.
- **DoLynk:** state is polled every 60 seconds, as Dahua recommends. Change it in **Configure → DoLynk polling interval**: a lower value updates faster, but DoLynk may reject or limit the requests. Hub messages (alarms, arming, SOS, tamper) are read separately, every 2 seconds. Opening a door with the alarm disarmed sends no message: it is seen on the next poll. For automations with doors, use the local connection.

In tests, a door changed about 6 seconds earlier locally than through the cloud.

### 8.1 What each device detects while disarmed
Some detectors only report a detection while the alarm is **armed**: when disarmed they send nothing to the hub, so Home Assistant cannot see it either. This is what happened **with the firmware the devices had when tested** (December 2026); another version may behave differently.

| Device | Model | Firmware tested | Disarmed | Armed |
|---|---|---|---|---|
| PIR motion detector | ARD1233-W2 | V1.000.0000002.0.R.20230203 | ❌ No motion reported | ✅ Motion reported |
| PIR camera | ARD1731-W2 | V1.000.0000004.0.R.20240817 (ARC3000H) | ❌ No motion and no automatic photo | ✅ Triggered + `AlarmLocal` event + automatic photo after 3 s |
| PIR camera | ARD1731-W2 | V1.000.0000010.0.R.261010 (ARC3800H) | ❌ No motion reported | Not tested |
| Door detector Plus · shock (vibration) | ARD324-W2 | V1.000.0000000.1.R.20230517 | ❌ Nothing reported | ✅ Alarm + `ShockAlarm` event |
| Door detector Plus · tilt | ARD324-W2 | V1.000.0000000.1.R.20230517 | ❌ Nothing reported | ✅ Alarm + `TiltAlarm` event |
| Door contact (open/closed) | ARD323-W2, ARD324-W2 | see above | ✅ Reported | ✅ Reported |
| Panic button | ARD821-W2 | V1.000.0000000.0.R.20211230 | ✅ Alarm + event | ✅ Triggered + alarm + event |

The panic button event is `RCEmergencyCall` through DoLynk and `AlarmLocal` on the local connection.

*Tilt:* the detector must stay tilted beyond the configured angle for longer than the delay. In our test, a 1-second delay triggered reliably. When testing it, keep the magnet attached so it is not mixed up with the door opening.

## 9. Arm and disarm
- Each area asks for the **Home Assistant code** with a keypad, to arm and to disarm.
- **Custom bypass** (the shield) = forced away arming.
- **Whole house:** you can create a panel that arms or disarms every area together with a keypad (see `dashboard/gisystem_dashboard.yaml`).
- **Arm anyway?:** if the hub rejects an arming made by a person (for example, an open door), a pop-up appears with the reasons and the buttons **Yes, arm** and **No**. **It is installed with the integration** (see 9.1). "Yes" forces the arming without asking for the code again.
- **Triggered while disarmed:** a panic button, an SOS or a 24-hour zone sets the area panel to *Triggered* even if it is disarmed. It goes back when someone disarms or after 3 minutes.
- **If Home Assistant restarts while the alarm is triggered (local network):** once it has started, the panel goes back to *Triggered* if the area is still armed in the same mode. If someone disarmed it meanwhile, it does not. Automations see the change again, so a notice may arrive twice. It only covers alarms that Home Assistant saw: not those that start while it is off, nor a panic button with the area disarmed. Tested with a real alarm on an ARC3800H.
- **Keypad locked:** if someone enters a wrong code several times, the keypad locks and the `KeypadLock` event arrives (action `Start`; when it unlocks, `Stop`). Useful to notify your phone: the example is in `docs/examples/automations.yaml`. It unlocks by itself after the "Lock time" (3 to 180 minutes); meanwhile you can arm and disarm from Home Assistant or DMSS.
- **Automations:** when an automation, a script or a voice assistant arms, it is forced automatically (if the option is enabled). The service `dahua_alarm.arm_with_confirmation` returns whether it armed and why not; to use it in an automation, add `response_variable`. **An automation does not need the code** to arm. **Disarming always asks for the code.**

### 9.0 The alarm card, with its own keypad
It comes with the integration. On a dashboard: **Edit → Add card → Dahua alarm**, or by hand with `type: custom:dahua-alarm-card`. If it is not listed, reload the page.
- **What it shows:** the whole house and each area. **Green**, armed. **Gray**, disarmed and ready. **Orange**, something to look at: what is open, which area is still off, or not connected. **Red**, triggered.
- **You see what is open before arming.** Local connection only; through DoLynk the area just says "Disarmed".
- **Options:** `title`, `entities` (areas; empty = all) and `show_areas: false` to see only the total.
- **Keypad:** the computer keyboard works too, including the number pad with Num Lock off. Each digit is visible for one second.

**Wrong codes:** after 3 errors the keypad locks for 1 minute; then 5, 10, 30 and 60 minutes, and then completely. This applies to every screen, including Home Assistant's own keypad, and is counted per user. The right code, while not locked, resets the count.
- **While locked you cannot disarm from Home Assistant**, not even with the right code. **You can still arm**, without a code; you cannot go from Away to Home.
- **To disarm right away:** DMSS, the keyfob or the physical keypad. That also releases the lock.
- **If everything is disarmed and the keypad is completely locked:** arm from Home Assistant, then disarm from DMSS, the keyfob or the physical keypad.
- **Restarting Home Assistant does not clear it.** Automations do not add errors and are never locked.

### 9.0.1 The recordings card, with the timeline
Shows a whole day of a recorder camera as a bar, like the recorder does: **green** for what is recorded, **yellow** for motion and **blue** for artificial intelligence (person, vehicle, pet, line crossing, intrusion). On a dashboard: **Edit → Add card → Dahua recordings**, or by hand with `type: custom:dahua-timeline-card`. Options: `title` and `camera` (the name of the camera to open with).

- **Tap a mark** to watch from a few seconds before it, without interruptions. Tap anywhere else on the bar to start at that time. Each jump takes a few seconds to open.
- **Zoom:** 24 h, 6 h, 1 h or 10 min, the mouse wheel or two fingers. When zoomed in, drag to move.
- **⏮ and ⏭** go from one event to the next. Tapping a type of alert below hides it and skips it, so you can go through people only.
- **Where the marks come from:** the recorder and the Home Assistant history, including that of the same camera added directly. Some recorders only mark "motion" even if the camera saw people: those marks go back as far as the history is kept (10 days by default).
- The recorder and Home Assistant must be on the same time.
- After 15 seconds on pause the video is closed and a **Resume** button is left.
- Each user only sees the cameras they are allowed to.

### 9.1 The "Arm anyway?" pop-up installs itself
Once the integration is installed, the pop-up works. **There is no automation to create and no other component to install**, which is why it is not in the automations list.
- **When it appears:** only if the hub rejects an arming made by a person. If an automation arms, nobody is asked: it is forced, if that option is enabled.
- **Where:** on every Home Assistant screen open with the user who armed. Nobody else sees it. Answering on one screen closes it on all of them.
- **How long:** 2 minutes, with the countdown in view. **If nobody answers, the alarm arms anyway**, because the person who armed it may have left believing it was on. A notification under the bell lists what was open. Home Assistant keeps the count, so it works even if you close the app. Closing the pop-up with the Back button is not an answer; to keep it disarmed, press **No**.
- **What cancels it:** pressing **No**, disarming from Home Assistant, or someone disarming any area of that hub with the keyfob, the keypad or DMSS. If no area was armed, the hub does not report that disarming: use **No**. It is also cancelled if Home Assistant restarts during those 2 minutes.
- **To keep it from arming by itself:** in **Configure**, turn off *Arm anyway if nobody answers the pop-up within 2 minutes*.
- **Several areas at once:** if more than one is rejected, they all go in the same pop-up and the answer applies to all of them.
- **If the screen was closed,** there is no pop-up, but a notification with the reasons stays under the bell. You can still arm with **Custom bypass**.
- **After installing or updating,** reload the page (or close and reopen the app) once on each screen.
- **If you already had the automation from the earlier example** (with browser_mod), delete it: otherwise you will see two pop-ups.

**To use it in your automations:** each rejection fires the event `dahua_alarm_arm_rejected` (area, mode, reasons and user). The `arms_unanswered` field says whether it will arm by itself. During those 2 minutes, `dahua_alarm.confirm_arm` arms anyway and `dahua_alarm.cancel_arm` discards it.

The pop-up, the door phone window and the cards (9.0 and 9.0.1) are the only things the integration adds to the screens. **It creates no automations:** the ones in `docs/examples/automations.yaml` are optional.

## 10. Removing devices and outages
- **Order:** the main device (hub, recorder or switch) always comes first, with what hangs from it below. The model, serial number and firmware of each accessory are in its **Model** sensor.
- **Remove an accessory (local connection):** remove it in DMSS and it disappears from Home Assistant by itself, with its entities, in less than a minute. One without signal or battery is not deleted: it is still on the hub and shows as offline. If the hub does not answer, nothing is deleted. If you remove the last one left, use the **Delete** button.
- **Remove with DoLynk:** if you stop sharing a hub, or remove an accessory, use the **Delete** button of that device. An accessory that is still on the hub cannot be deleted, even without signal: remove it from the hub first. When a hub is no longer shared, a notice also appears in Repairs.
- **If the hub loses power or network:** when it comes back, Home Assistant picks it up again by itself. As an optional fallback there is an example automation that reloads the integration.

### 10.1 New firmware notice
For devices connected on the local network: hubs and their accessories, cameras, door phones, indoor monitors, recorders and switches. It does not cover DoLynk entries or cameras seen only through the recorder.
- **Where it looks:** the public download center of Dahua, by model. Home Assistant needs internet; the devices do not. DMSS may say a device is up to date when a newer version is already published.
- **How often:** every 3 months by default. **Configure**, in any local entry, lets you choose 3, 6 or 12 months, or never; changing it in one changes it for every device.
- **Search now:** **Developer tools → Actions → Check for new firmware** (`dahua_alarm.check_firmware`, administrators only). It can take a minute or more and returns the result for each device.
- **The notice:** a single one in **Settings → Repairs**, plus a notification. It shows the installed version, the published one and a link to the official file. Every device comes ticked: leave ticked the ones you want to ignore and press **Ignore selected**. They appear again after the chosen period, or earlier if another version is published. When a device is updated, its notice clears by itself.
- **If the device is not on the website,** the result is `unknown`, never "up to date". If the exact file for your device cannot be confirmed, the notice says so.
- **It installs nothing.** Update from DMSS or, for a switch, from its web page.

> **You update at your own risk.** A power cut, a failure or the wrong file can leave the device unusable. Neither this integration nor its author is responsible for any damage it may cause.

## 11. If a device does not work as expected
If a device cannot be added, does not show something it should, or a setting does not respond, open an *issue* at <https://github.com/Guillermo011276/dahua-alarm-ha/issues> with:
- **Model**, as printed on the label, and **firmware version**.
- **Connection:** local network or DoLynk, and the versions of the integration and of Home Assistant.
- **What happens** and what you expected. If it also happens or works in DMSS, say so.
- **Diagnostics file.** On the device's page in Home Assistant, ⋮ menu → **Download diagnostics**. For a hub it can take up to two minutes.
- If the device could not even be added, there is no diagnostics file: copy the **error message** instead.

**Do not post serial numbers, passwords, QR codes or public IP addresses.** The serial number is not needed: the model and the firmware are what identify a device, and the serial number could help someone try to reach yours. The diagnostics file hides passwords, keys, serial numbers and IP addresses, but it may include the names you gave to your devices: review it before posting it.

With that information we can look into the device and add or correct it. Some cases depend on information that only Dahua has, so we cannot promise a date or that every model will work.

**Two common cases that are not a device fault:**
- **The integration is missing from Devices & services.** Home Assistant does not show an integration without devices, nor one with all of them disabled. Add it with **Add integration → Dahua All-in-One**; disabled ones can be shown with the filter on that page.
- **Over a VPN, the device is found but never finishes loading** ("long answers do not arrive"). The VPN is dropping large packets: lower its **MTU to 1280** on the computer or router that opens it. It happened to us with an XVR and this solved it.

**Advanced:** the service `dahua_alarm.local_query` (administrators only) calls a read function of a local device (hub, camera, door phone, recorder or switch) and returns the answer. Use it from **Developer tools → Actions**, where each field is explained.

## 12. Security
- Passwords and keys stay in Home Assistant only.
- The local protocol does not encrypt the hub password when arming. Keep hubs and cameras on a separate network and do not reuse that password.
- Do not share screenshots with passwords, codes or customer data.
- If a DoLynk key is exposed, regenerate it (**Refresh**) and enter it again in the integration.

## 13. Restarts
Any change to the integration's code needs a Home Assistant restart; reloading the integration is not enough. Changing settings from the entities does not need a restart.

## 14. Support the project
This integration is free and developed independently. If it is useful to you, you can help it keep going:
- **Donate** through [GitHub Sponsors](https://github.com/sponsors/Guillermo011276), once or monthly, any amount. It helps cover the time spent on development, fixes and support.
- **Star** the [repository](https://github.com/Guillermo011276/dahua-alarm-ha): it is free and helps other people find it.
- **Tell us how it works with your device**, especially if it is not on the tested list (section 11).

Donating is optional: every feature is available to everyone. Thank you!
