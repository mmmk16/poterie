# poterie

ローカルLLMを利用するためのハーネスです。外に出したくないドキュメントの編集、履歴を残したくない調査のために利用することを想定しています。

アプリケーションの仕様は[ARCHITECTURE.md](ARCHITECTURE.md) に記載。

## Dependencies
- Docker Desktop
- llama.cpp
- uv
- node
- npm
- GGUF のモデルファイル

## Install 

```sh
git clone https://github.com/mmmk16/poterie.git
cd poterie

# Create tool container.
uv run poterie toolbox build

```

## Getting started


### アプリの作成
```sh
cd app
npm install
# Test build
npm start
# Create app bundle. (app/dist/mac-arm64/poterie.app)
npm run dist
```

### モデルの設定
アプリを開き、設定（⌘,）の「推論サーバ」で GGUF のモデルファイルを選び、「適用して再起動」を押します。

### 外部との通信
メイン画面から作るプロジェクトは、どの宛先にも接続できます。外に出したくないファイルを扱うときは、設定の「プロジェクト」で「許可した宛先だけ」を選択し、宛先を空にしてください。

### Test

```sh
# test core
uv run pytest -q 
uv run pytest -m docker -q

# test app
cd app
npm test 
npm run typecheck
```

### CLI
アプリの起動中は、CLIからも命令を送ることができます。

```sh
uv run poterie --help
uv run poterie chat new "このフォルダの中身を一覧にして"
uv run poterie chat list
uv run poterie chat show 1
```

### 設定ファイルと記録データ

`~/.poterie/` に配置

| ファイル | 中身 |
|---|---|
| `config.toml` | 設定ファイル |
| `poterie.db` | 会話と操作の記録 |
| `memory.md`、`projects/<id>/memory.md` | プロジェクトごとのエージェントの記憶 |
| `llama-server.log` | 推論サーバの出力 |


## ライセンス

[MIT](LICENSE)
