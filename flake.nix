{
  description = "loom — a beautiful TUI for discovering, installing, and managing NixOS packages";

  inputs = {
    nixpkgs.url = "github:NixOS/nixpkgs/nixos-unstable";
  };

  outputs =
    { self, nixpkgs }:
    let
      systems = [
        "x86_64-linux"
        "aarch64-linux"
        "x86_64-darwin"
        "aarch64-darwin"
      ];
      forAllSystems = f: nixpkgs.lib.genAttrs systems (system: f nixpkgs.legacyPackages.${system});
      version = "0.1.0";
    in
    {
      packages = forAllSystems (
        pkgs:
        let
          python = pkgs.python3;
          loom = python.pkgs.buildPythonApplication {
            pname = "loom";
            inherit version;
            pyproject = true;
            src = self;

            nativeBuildInputs = [ python.pkgs.setuptools ];
            propagatedBuildInputs = [
              python.pkgs.textual
              python.pkgs.httpx
            ];

            doCheck = true;
            checkPhase = ''
              runHook preCheck
              PYTHONPATH="$PWD''${PYTHONPATH:+:$PYTHONPATH}" \
                ${python.interpreter} -m unittest discover -s tests -v
              runHook postCheck
            '';

            meta = {
              description = "A TUI for weaving packages into your NixOS system";
              homepage = "https://github.com/loom/loom";
              license = pkgs.lib.licenses.mit;
              mainProgram = "loom";
              platforms = pkgs.lib.platforms.linux ++ pkgs.lib.platforms.darwin;
            };
          };
        in
        {
          inherit loom;
          default = loom;
        }
      );

      apps = forAllSystems (pkgs: {
        default = {
          type = "app";
          program = "${pkgs.lib.getExe self.packages.${pkgs.system}.loom}";
        };
      });

      devShells = forAllSystems (pkgs: {
        default = pkgs.mkShell {
          packages = [
            (pkgs.python3.withPackages (
              ps: with ps; [
                httpx
                pytest
                pytest-asyncio
                textual
              ]
            ))
            pkgs.nixfmt-rfc-style
            pkgs.ruff
          ];

          shellHook = ''
            export NIX_CONFIG="''${NIX_CONFIG:-experimental-features = nix-command flakes}"
            echo "◆ loom dev shell"
            echo "  run:  python -m loom --demo"
            echo "  test: python -m unittest discover -s tests -v"
          '';
        };
      });

      formatter = forAllSystems (pkgs: pkgs.nixfmt-rfc-style);
    };
}
