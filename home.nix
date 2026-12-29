{ config, lib, pkgs, ... }:

let
  dotfiles = "${config.home.homeDirectory}/.dotfiles";
  managedState = "${config.home.homeDirectory}/.local/state/home-manager-managed";
  npmGlobals = [
    "ccstatusline"
    "gh-axi"
    "tasks-axi"
    "chrome-devtools-axi"
    "lavish-axi"
    "quota-axi"
    "deepsec"
    "pnpm"
    "@tauri-apps/cli"
    "@openai/codex-security"
  ];
  imperativeTools = [
    "ccwarriors"
    "rusttoolchain"
    "bend"
  ];
  uvTools = [
    "graphifyy"
  ];
  mcpServers = {
    idea-reality = {
      command = "/opt/homebrew/bin/uvx";
      args = [ "idea-reality-mcp@latest" ];
    };
    playwright = {
      command = "/opt/homebrew/bin/npx";
      args = [ "-y" "@playwright/mcp@latest" "--headless" "--isolated" "--idle-timeout" "300000" ];
    };
  };
  sharedSkills = builtins.attrNames (
    lib.filterAttrs (_: kind: kind == "directory") (builtins.readDir ./agents/skills)
  );
  codexSkillLinks = lib.listToAttrs (
    map (skill: lib.nameValuePair ".codex/skills/${skill}" {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/skills/${skill}";
      force = true;
    }) sharedSkills
  );
in

{
  home.username = "chaoticqubit";
  home.homeDirectory = "/Users/chaoticqubit";
  home.stateVersion = "24.11";
  home.packages = with pkgs; [
    ripgrep
    sccache
    fd
    fzf
    jq
    lazygit
    neovim
  ];
  fonts.fontconfig.enable = true;
  home.sessionVariables.EDITOR = "nvim";

  home.activation.brewCerts = config.lib.dag.entryAfter [ "writeBoundary" ] ''
    hmPath="$PATH"
    export PATH="$PATH:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    for formula in $(brew list --formula -1 | grep '^openssl@'); do
      if [ ! -s "$(brew --prefix)/etc/$formula/cert.pem" ]; then
        run brew postinstall ca-certificates "$formula"
      fi
    done
    export PATH="$hmPath"
  '';

  home.activation.npmGlobals = config.lib.dag.entryAfter [ "writeBoundary" "brewCerts" ] ''
    hmPath="$PATH"
    export PATH="$PATH:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
    declared="${builtins.concatStringsSep " " npmGlobals}"
    manifest="${managedState}/npm-globals"
    run mkdir -p "${managedState}"
    if [ -f "$manifest" ]; then
      while read -r pkg; do
        if [ -z "$pkg" ]; then
          continue
        fi
        case " $declared " in
          *" $pkg "*) ;;
          *) run npm uninstall -g "$pkg" ;;
        esac
      done < "$manifest"
    fi
    if [ -n "$declared" ]; then
      run npm install -g $(printf '%s@latest ' $declared)
    fi
    printf '%s\n' $declared > "$manifest"
    export PATH="$hmPath"
  '';

  home.activation.uvTools = config.lib.dag.entryAfter [ "writeBoundary" ] ''
    hmPath="$PATH"
    export PATH="$PATH:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:$HOME/.local/bin"
    declared="${builtins.concatStringsSep " " uvTools}"
    manifest="${managedState}/uv-tools"
    run mkdir -p "${managedState}"
    if [ -f "$manifest" ]; then
      while read -r pkg; do
        if [ -z "$pkg" ]; then
          continue
        fi
        case " $declared " in
          *" $pkg "*) ;;
          *) run uv tool uninstall "$pkg" ;;
        esac
      done < "$manifest"
    fi
    for pkg in $declared; do
      run uv tool install --upgrade "$pkg"
    done
    printf '%s\n' $declared > "$manifest"
    export PATH="$hmPath"
  '';

  home.activation.mcpServers = config.lib.dag.entryAfter [ "writeBoundary" ] ''
    export MCP_SERVERS_JSON=${lib.escapeShellArg (builtins.toJSON mcpServers)}
    run mkdir -p "${managedState}"
    run /usr/bin/python3 ${./agents/mcp-sync.py} \
      "${managedState}/mcp-servers" \
      "code=$HOME/.claude.json" \
      "desktop=$HOME/Library/Application Support/Claude/claude_desktop_config.json"
  '';

  home.activation.imperativeTools = config.lib.dag.entryAfter [ "writeBoundary" ] ''
    hmPath="$PATH"
    export PATH="$PATH:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"

    install_ccwarriors() {
      if [ ! -x "$HOME/.ccwarriors/bin/ccwarriors" ]; then
        curl -fsSL https://ccwarriors.xyz/install.sh | CCWARRIORS_NO_RUN=1 CCWARRIORS_REF=badge bash
        if [ ! -x "$HOME/.ccwarriors/bin/ccwarriors" ]; then
          echo "error: the ccwarriors installer finished but left no executable at ~/.ccwarriors/bin/ccwarriors" >&2
          return 1
        fi
      fi
      if [ ! -f "$HOME/.claude-warriors/config.json" ]; then
        echo "ccwarriors is installed but not logged in; run 'ccwarriors' once, then rebuild to start background sync"
        return 0
      fi
      "$HOME/.ccwarriors/bin/ccwarriors" autosync on
    }

    uninstall_ccwarriors() {
      launchctl bootout "gui/$(id -u)/xyz.ccwarriors.sync" 2>/dev/null || true
      pkill -f '\.ccwarriors/cli\.js' 2>/dev/null || true
      rm -f "$HOME/Library/LaunchAgents/xyz.ccwarriors.sync.plist"
      rm -f "$HOME/.local/bin/ccwarriors"
      rm -rf "$HOME/.ccwarriors" "$HOME/.claude-warriors"
    }

    install_rusttoolchain() {
      rustup="$(brew --prefix rustup)/bin/rustup"
      if [ ! -x "$rustup" ]; then
        echo "rustup is not installed yet (homebrew brews); rebuild once more after brew bundle has run"
        return 0
      fi
      "$rustup" default stable
      "$rustup" update stable
    }

    uninstall_rusttoolchain() {
      rm -rf "$HOME/.rustup" "$HOME/.cargo"
    }

    install_bend() {
      local home="$HOME/.bend"
      local installer ver sum
      if ! installer="$(curl --proto '=https' --tlsv1.2 --connect-timeout 10 --max-time 30 -fsSL https://bend-lang.com/install.sh)"; then
        if [ -x "$home/bin/bend" ]; then
          echo "warning: cannot reach bend-lang.com to find the latest Bend; keeping $(cat "$home/.version" 2>/dev/null)" >&2
          return 0
        fi
        echo "error: cannot reach bend-lang.com to find the latest Bend, and none is installed" >&2
        return 1
      fi
      ver="$(printf '%s\n' "$installer" | sed -n 's/^VER="\([^"]*\)"$/\1/p')"
      sum="$(printf '%s\n' "$installer" | sed -n 's/^SHA_DARWIN_ARM64="\([^"]*\)"$/\1/p')"
      if ! [[ "$ver" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || ! [[ "$sum" =~ ^[0-9a-f]{64}$ ]]; then
        echo "error: bend-lang.com/install.sh no longer declares VER and SHA_DARWIN_ARM64 in the expected form" >&2
        return 1
      fi
      if [ -x "$home/bin/bend" ] && [ "$(cat "$home/.version" 2>/dev/null)" = "$ver" ]; then
        return 0
      fi
      local name="bend-$ver-darwin-arm64.tar.gz"
      local tmp
      tmp="$(mktemp -d)"
      if ! curl --proto '=https' --tlsv1.2 --connect-timeout 10 -fsSL -o "$tmp/$name" "https://github.com/bendlang/bend/releases/download/v$ver/$name"; then
        echo "error: downloading $name from github.com failed" >&2
        rm -rf "$tmp"
        return 1
      fi
      if [ "$(shasum -a 256 "$tmp/$name" | cut -d' ' -f1)" != "$sum" ]; then
        echo "error: $name does not match the sha256 bend-lang.com/install.sh declares" >&2
        rm -rf "$tmp"
        return 1
      fi
      tar -xzf "$tmp/$name" -C "$tmp"
      mkdir -p "$home/bin"
      rm -rf "$home/bend2" "$home/guide"
      mv "$tmp/bend/bend2" "$tmp/bend/guide" "$home/"
      mv -f "$tmp/bend/bin/bend" "$home/bin/bend"
      printf '%s\n' "$ver" > "$home/.version"
      rm -rf "$tmp"
    }

    uninstall_bend() {
      rm -rf "$HOME/.bend"
    }

    declared="${builtins.concatStringsSep " " imperativeTools}"
    manifest="${managedState}/imperative-tools"
    run mkdir -p "${managedState}"
    if [ -f "$manifest" ]; then
      while read -r tool; do
        if [ -z "$tool" ]; then
          continue
        fi
        case " $declared " in
          *" $tool "*) ;;
          *)
            if ! command -v "uninstall_$tool" >/dev/null 2>&1; then
              echo "error: $tool was dropped from imperativeTools but its uninstall_$tool recipe is gone too, so it cannot be removed" >&2
              echo "       restore the recipe in home.nix, rebuild once to uninstall it, then delete the recipe" >&2
              exit 1
            fi
            run "uninstall_$tool"
            ;;
        esac
      done < "$manifest"
    fi
    for tool in $declared; do
      if ! command -v "install_$tool" >/dev/null 2>&1; then
        echo "error: imperativeTools lists $tool but home.nix defines no install_$tool recipe" >&2
        exit 1
      fi
      run "install_$tool"
    done
    printf '%s\n' $declared > "$manifest"
    export PATH="$hmPath"
  '';

  programs.zsh = {
    enable = true;
    autosuggestion.enable = true;
    syntaxHighlighting.enable = true;
      
    shellAliases = {
      vim = "nvim";
      ".." = "cd ..";
      add = "git add .";
      push = "git push";
      pull = "git pull";
      m = "git switch main";
      cc = "claude --dangerously-skip-permissions";
      co = "codex --full-auto";
    };
    initContent = ''
      bindkey '^f' autosuggest-accept
      export PATH="/opt/homebrew/opt/rustup/bin:$HOME/.cargo/bin:$PATH"
      export PATH="$HOME/.local/bin:$HOME/.bend/bin:$PATH:$HOME/.kiri/bin"

      commit() {
	git commit -m "$*"
      }
    '';
  };

  programs.git = {
    enable = true;
    settings = {
      core.autocrlf = "input";
      user = {
        name = "chaoticqubit";
        email = "chaoticqubit@gmail.com";
      };
    };
  };

  programs.starship = {
    enable = true;
    settings = {
      add_newline = false;
      format = "$directory$git_branch$git_status$cmd_duration$line_break$character";
      character = {
	success_symbol = "[❯](purple)";
	error_symbol = "[❯](red)";
      };
      cmd_duration.format = "[$duration]($style) ";
    };
  };

  xdg.configFile."nvim".source = ./nvim;
  xdg.configFile."wezterm".source = ./wezterm;
  xdg.configFile."herdr/config.toml".source = ./herdr/config.toml;
  xdg.configFile."herdr/sounds/silent.mp3".source = ./herdr/sounds/silent.mp3;
  xdg.configFile."ccstatusline/settings.json" = {
    source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/ccstatusline/settings.json";
    force = true;
  };
  home.file = codexSkillLinks // {
    ".local/bin/afplay" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/herdr/afplay";
      force = true;
    };
    ".claude/settings.json" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/settings.json";
      force = true;
    };
    ".claude/skills" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/skills";
      force = true;
    };
    ".claude/hooks" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/hooks";
      force = true;
    };
    ".claude/agents" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/subagents";
      force = true;
    };
    ".claude/rules/pstack-models.md" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/rules/pstack-models.md";
      force = true;
    };
    ".claude/CLAUDE.md" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/AGENTS.md";
      force = true;
    };
    ".claude/.i-have-adhd-always" = {
      text = "";
      force = true;
    };
    ".codex/AGENTS.md" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/AGENTS.md";
      force = true;
    };
    ".codex/hooks.json" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/codex/hooks.json";
      force = true;
    };
    ".codex/config.toml" = {
      source = config.lib.file.mkOutOfStoreSymlink "${dotfiles}/agents/codex/config.toml";
      force = true;
    };
  };
}
