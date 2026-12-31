# Installation · Dahua All-in-One for Home Assistant

A guide for any Home Assistant user. There are two ways to connect:
- **Directly on the local network (recommended):** for alarm hubs, cameras, door phones, indoor monitors, recorders and managed switches. You only need the user and password of each device. You can go straight to "Install".
- **Through DoLynk (cloud):** only for alarm hubs and cameras. It needs a developer account and an approval that can take up to 24 hours.

## Before you start (DoLynk only)
1. A Dahua AirShield hub added to the DMSS app.
2. A developer account at [DoLynk Developer](https://open.dolynkcloud.com).
3. In the console, create an **Open IoT** product and subscribe to the **Open Application**, **Alarm Hub** and **Universal** packages.
4. Request **Open Application** on the product page and wait for the approval (up to 24 h).
5. Once approved, on the product page:
   - Product Management → your product → **Product Overview** → **AK/SK Info** → **Verify**, and copy the **product's Access Key** and **Secret Access Key**. The account's "Primary AccessKey" does not work.
   - Write down the **Product ID**.
6. Share the hub: Product Overview → Open Application has the **link** (or QR code). Open it, sign in with the **DMSS account that owns the hub**, choose the hub and accept.

Keep the AccessKey and SecretAccessKey in your password manager. Do not paste them in chats or shared documents.

## Install

### Option A · Script
It needs the **Terminal & SSH** add-on in Home Assistant.

1. Open Terminal & SSH.
2. Run:
   ```sh
   curl -fsSL https://raw.githubusercontent.com/Guillermo011276/dahua-alarm-ha/main/tools/instalar_en_ha.sh | sh
   ```
3. The script copies the integration to `/config/custom_components/dahua_alarm/`. It does not ask for credentials.

### Option B · Manual
1. Download the repository from GitHub (Code → Download ZIP).
2. Copy the `custom_components/dahua_alarm/` folder into the `custom_components/` folder of your Home Assistant, with the File editor or the Samba share add-on. It must be complete, with its `local/`, `translations/` and `brand/` subfolders.

### Option C · Marketplace / HACS (recommended: it tells you when there is a new version)
1. Open the **Marketplace** and choose **Add from link**.
2. Paste `https://github.com/Guillermo011276/dahua-alarm-ha` and add it. The first time, Home Assistant asks you to connect a GitHub account: it shows a code to enter on GitHub.
3. Search for "Dahua All-in-One" and install it.

With HACS on older versions: HACS → ⋮ → Custom repositories → add the same address, category **Integration**, and install "Dahua All-in-One".

## After copying
1. Restart Home Assistant (Settings → System → Restart).
2. Settings → Devices & services → **Add integration** → search for **Dahua All-in-One**.
3. Choose how to add the device:
   - **Search the network (recommended):** lists the Dahua devices found. It first asks which network to search: leave it empty for the one Home Assistant is on, or enter any IP address of another network (VLAN), one network at a time. Tick one, or several that share the same user and password.
   - **By IP address:** if the search does not find it. The integration asks the device what it is.
   - **Through DoLynk (cloud):** the product's AccessKey and SecretAccessKey, the Product ID and the region (Frankfurt, Oregon or Singapore: the one of your product).
4. On the local network, the user and password are those **of the device** (not the DMSS or DoLynk ones). Then you give it a name and an area.
5. To arm and disarm a hub from Home Assistant, open **Configure** in the entry and set a code. Through DoLynk the hub's password is also needed. Without a code, the panel is read-only.
6. Reload the page (or close and reopen the app) once on each screen. The integration installs the **"Arm anyway?"** pop-up, which appears if the hub rejects an arming. There is no automation to create: see section 9.1 of the manual.

What each device and connection does: see `docs/MANUAL-EN.md`.

## Common errors
| Message | What to check |
|---|---|
| "DoLynk rejected the credentials" | AccessKey and SecretAccessKey copied in full, without spaces. The product is approved and has Open Application. |
| "The device rejected the user or password" | They must be the device's own, not the DMSS ones. After several failed attempts the device locks the user for a few minutes. |
| "Could not connect to the device at that address and port" | The IP address, and that Home Assistant can reach the device's network. Hubs, door phones and indoor monitors use port 5000 (80 on hubs such as the ARC3000H); cameras and recorders use 37777 (80 on old recorders). Video uses 554 and switches use 80. |
| "Could not connect to DoLynk" | Home Assistant's internet access and the chosen region. |
| The integration is not in the list | The folder is in `custom_components/dahua_alarm/` and Home Assistant was restarted. |

## Security
- Credentials stay in Home Assistant's local storage.
- Do not share screenshots with visible passwords or keys.
- If a key is exposed, regenerate it in the DoLynk console and enter it again in the integration.
