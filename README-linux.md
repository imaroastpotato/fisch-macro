# Fisch macro – Arch Linux

Casts and reels in Fisch by watching the screen. Roblox runs on Linux through **Sober**.
Works in fish, bash or zsh.

## 1. Install (once)
```
sudo pacman -S python tk python-evdev python-xlib python-numpy python-pillow xdotool flatpak
flatpak install flathub org.vinegarhq.Sober
```
Optional extras:
- Hyprland or Sway users: `sudo pacman -S grim` (needed to see the screen on Wayland)
- fish names/XP/value in the summary: `sudo pacman -S tesseract tesseract-data-eng`
- free AI helper: `sudo pacman -S ollama` then `ollama pull gemma3:12b`

## 2. Permissions (once) – the macro clicks through a virtual mouse
```
sudo usermod -aG input $USER
echo 'KERNEL=="uinput", GROUP="input", MODE="0660", OPTIONS+="static_node=uinput"' | sudo tee /etc/udev/rules.d/99-fisch-uinput.rules
echo uinput | sudo tee /etc/modules-load.d/uinput.conf
sudo modprobe uinput
sudo udevadm control --reload
sudo udevadm trigger
```
Then **log out and back in** (or reboot).

## 3. Desktop session – the macro has to see the screen
| You use | Works? |
|---|---|
| any **X11** session (i3, Xfce, Plasma (X11), Cinnamon...) | yes, best |
| **Hyprland** or **Sway** | yes, with `grim` installed |
| **KDE Plasma Wayland** / **GNOME Wayland** | no – log out and pick an X11 session at the login screen. KDE: `sudo pacman -S plasma-x11-session`, then choose "Plasma (X11)" |

## 4. Check everything
```
./run-linux.sh --doctor
```
Open Sober with Fisch first. It checks every part and tells you exactly what to fix.
Results are saved in `doctor.txt` (plus `debug/doctor_view.png` = what the macro sees).

## 5. Run
```
./run-linux.sh
```
- In Fisch: rod in hotbar slot **3** (other slot: change `"rod_key"` in `config.json`),
  stand at water, keep the Sober window visible, press **F6**.
- **F6** start/pause (shows a catch summary) · **F7** quit · **F8** teach mode.
- Don't use the mouse while it runs (it moves it).

## Something wrong?
Send `doctor.txt`, `macro.log` and `debug/doctor_view.png` to whoever gave you this.
- Window not found: set it by hand in `config.json`:
  `"window_rect": [x, y, width, height]` (the Sober window's position and size).
- Reel never detected: press F8, catch 1–2 fish yourself, F8 again, then
  `./run-linux.sh --calibrate`.
- Permission errors about uinput/input: redo step 2 and log out/in.

Use at your own risk: automating Roblox may be against its rules.
