local wezterm = require("wezterm")
local mux = wezterm.mux
local config = wezterm.config_builder()

local is_windows = os.getenv("OS") and os.getenv("OS"):lower():find("windows")
local is_macos = wezterm.target_triple:lower():find("darwin") ~= nil

wezterm.on('gui-startup', function(cmd)
  if cmd and type(cmd.domain) == "table" and cmd.domain.DomainName then
    return
  end
  if not is_macos or (cmd and cmd.args and #cmd.args > 0) then
    mux.spawn_window(cmd or {})
    return
  end

  local _, _, window = mux.spawn_window(cmd or {})
  local gui_window = window:gui_window()
  assert(gui_window, "Startup must create a GUI window")
  gui_window:maximize()
end)

-- ui
config.color_scheme = "rose-pine-moon"
config.max_fps = 120
config.font = wezterm.font("Hack Nerd Font")
config.font_size = 13.0

config.enable_tab_bar = true
config.hide_tab_bar_if_only_one_tab = true
config.window_decorations = "TITLE | RESIZE"
config.window_frame = {
	font = wezterm.font("Hack Nerd Font", { weight = "Bold" }),
}

config.inactive_pane_hsb = {
	saturation = 0.0,
	brightness = 0.5,
}

if is_windows then
	config.win32_system_backdrop = "Acrylic"
	config.window_background_opacity = 0.7
	config.window_frame.font_size = 10.0
end

if is_macos then
	config.default_prog = { "/usr/bin/env", "-u", "HERDR_ENV", "/bin/zsh", "-lc", "exec /opt/homebrew/bin/herdr" }
	config.window_background_opacity = 0.8
	config.macos_window_background_blur = 50
	config.window_frame.font_size = 13.0
end

--shell
if is_windows then
	config.default_domain = "WSL:Ubuntu-24.04"
end

--keys
local maximize_window = wezterm.action_callback(function(window, _pane)
	window:maximize()
end)

config.disable_default_key_bindings = true
config.leader = { key = "Space", mods = "CTRL" }
config.keys = {
	{
		key = "v",
		mods = "CMD",
		action = wezterm.action({ PasteFrom = "Clipboard" }),
	},
	{
		key = "c",
		mods = "LEADER",
		action = wezterm.action.SpawnTab("CurrentPaneDomain"),
	},
}

if is_macos then
  table.insert(config.keys, {
    key = 'b', mods = 'CTRL|OPT', action = wezterm.action.SendString('\x1b\x02'),
  })
  table.insert(config.keys, {
    key = 'd', mods = 'CTRL|OPT', action = wezterm.action.SendString('\x1b\x04'),
  })
  table.insert(config.keys, {
    key = 'LeftArrow', mods = 'CTRL|OPT',
    action = wezterm.action.SendString('\x1b[1;7D'),
  })
  table.insert(config.keys, {
    key = 'RightArrow', mods = 'CTRL|OPT',
    action = wezterm.action.SendString('\x1b[1;7C'),
  })
end

return config
