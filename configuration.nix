{ ... }:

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
    };
    dock.autohide = false;
    finder.FXPreferredViewStyle = "Nlsv";
    trackpad.Clicking = true;
  };

  nix-homebrew = {
    enable = true;
    autoMigrate = true;
    user = "chaoticqubit";
  };
  homebrew = {
    enable = true;
    onActivation.cleanup = "zap"; # remove everything not listed here
    onActivation.autoUpdate = true;
    onActivation.upgrade = true;
    onActivation.extraFlags = [ "--force" ];
    casks = [
      "wezterm"
      "claude-code@latest"
      "entireio/tap/entire"
      "codex"
      "orbstack"
      "libracoder/kiri/kiri"
    ];

    taps = [
      "hashicorp/tap"
      "entireio/tap"
      "libracoder/kiri"
      "greptileai/tap"
    ];

    brews = [
      "node"
      "azure-cli"
      "hashicorp/tap/terraform"
      "golangci-lint"
      "actionlint"
      "pre-commit"
      "typst"
      "yt-dlp"
      "whisper-cpp"
      "htop"
      "tmux"
      "gh"
      "sqlite"
      "ggml"
      "bun"
      "codeburn"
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
    ];
  };
}
