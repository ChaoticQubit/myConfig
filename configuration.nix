{ config, pkgs, ... }:

{
  nix.enable = false;

  nixpkgs.config.allowUnfree = true;
  nixpkgs.hostPlatform = "aarch64-darwin";

  system.primaryUser = "chaoticqubit";
  users.users.chaoticqubit = {
    home = "/Users/chaoticqubit";
  };
  system.stateVersion = 6;
  system.defaults = {
    NSGlobalDomain = {
      AppleInterfaceStyle = "Dark";
      KeyRepeat = 2;
      InitialKeyRepeat = 15;
      _HIHideMenuBar = false;
      AppleShowAllExtensions = true;
      AppleIconAppearanceTheme = "RegularDark";
      ApplePressAndHoldEnabled = false;
      AppleScrollerPagingBehavior = true;
      NSTableViewDefaultSizeMode = 2;
      "com.apple.sound.beep.feedback" = 1;
      "com.apple.swipescrolldirection" = false;
      "com.apple.trackpad.scaling" = 3.0;
    };
    ".GlobalPreferences"."com.apple.mouse.scaling" = 1.0;
    dock = {
      autohide = false;
      expose-group-apps = false;
      magnification = false;
      mineffect = "genie";
      minimize-to-application = true;
      orientation = "bottom";
      show-recents = false;
      showAppExposeGestureEnabled = true;
      tilesize = 53;
    };
    finder = {
      FXPreferredViewStyle = "icnv";
      FXRemoveOldTrashItems = true;
      NewWindowTarget = "Desktop";
      ShowExternalHardDrivesOnDesktop = false;
      ShowHardDrivesOnDesktop = false;
      ShowPathbar = true;
      ShowRemovableMediaOnDesktop = false;
    };
    screensaver = {
      askForPassword = true;
      askForPasswordDelay = 5;
    };
    trackpad.Clicking = true;
    menuExtraClock = {
      ShowAMPM = true;
      ShowDayOfWeek = true;
      ShowSeconds = true;
    };
    WindowManager = {
      EnableStandardClickToShowDesktop = false;
      EnableTiledWindowMargins = false;
    };
    CustomUserPreferences = {
      NSGlobalDomain = {
        AppleMenuBarVisibleInFullscreen = false;
        AppleMiniaturizeOnDoubleClick = false;
        NSCloseAlwaysConfirmsChanges = true;
      };
      "com.apple.screencapture".showsClicks = true;
    };
  };

  power = {
    restartAfterFreeze = true;
    sleep.allowSleepByPowerButton = true;
  };
  system.activationScripts.postActivation.text = ''
    pmset -b displaysleep 5 sleep 10 disksleep 10 powernap 0 womp 0
    pmset -c displaysleep 15 sleep 0 disksleep 10 powernap 1 womp 1
  '';

  home-manager.backupFileExtension = "before-home-manager";

  nix-homebrew = {
    enable = true;
    autoMigrate = true;
    user = "chaoticqubit";
  };
  system.activationScripts.preActivation.text = ''
    if [ -d /opt/homebrew ] && [ ! -d /opt/homebrew/libexec ]; then
      mkdir -p /opt/homebrew/libexec
      chown ${config.system.primaryUser}:admin /opt/homebrew/libexec
      chmod 775 /opt/homebrew/libexec
    fi
  '';
  fonts.packages = [ pkgs.nerd-fonts.hack ];
  homebrew = {
    enable = true;
    onActivation.cleanup = "uninstall"; # remove everything not listed here
    onActivation.autoUpdate = true;
    onActivation.upgrade = true;
    onActivation.extraFlags = [ "--force" ];
    casks = [
      "wezterm@nightly"
      "claude-code@latest"
      "codex"
      "libracoder/kiri/kiri"
      "android-studio"
      "antigravity-ide"
      "audacity"
      "azure-cli"
      "bambu-studio"
      "blender"
      "brave-browser"
      "chatgpt"
      "claude"
      "coderabbit"
      "discord"
      "expressvpn"
      "font-fira-code"
      "google-chrome"
      "iterm2"
      "linear"
      "obs"
      "obsidian"
      "postman"
      "stats"
      "visual-studio-code"
      "vlc"
      "zoom"
      "rectangle"
    ];

    taps = [
      "hashicorp/tap"
      "libracoder/kiri"
      "greptileai/tap"
      "getagentseal/codeburn"
    ];

    brews = [
      "node"
      "ca-certificates"
      "openssl@4"
      "hashicorp/tap/terraform"
      "golangci-lint"
      "actionlint"
      "pre-commit"
      "typst"
      "yt-dlp"
      "whisper.cpp"
      "tmux"
      "gh"
      "sqlite"
      "ggml"
      "bun"
      "getagentseal/codeburn/codeburn"
      "luarocks"
      "luajit"
      "herdr"
      "ffmpeg"
      "ollama"
      "shellcheck"
      "elan-init"
      "go"
      "delve"
      "uv"
      "rustup"
      "nuclei"
      "llama.cpp"
      "lima"
      "qemu"
      "cargo-nextest"
      "cargo-mutants"
      "rtk"
      "greptileai/tap/greptile"
      "xcodegen"
      "ios-deploy"
      "libimobiledevice"
      "cocoapods"
      "mas"
    ];
  };
}
