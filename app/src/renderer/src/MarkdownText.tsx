import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";

/**
 * モデルの答えを Markdown として描く。表・打ち消し線・チェックリスト・URL の自動リンクも扱う。
 * モデルの出力は信頼しない。react-markdown は生の HTML を描かない。
 */
export function MarkdownText({ text }: { text: string }) {
  return (
    <Markdown
      remarkPlugins={[remarkGfm]}
      components={{
        // 幅の広い表は、表だけを横に送れるようにする。
        table: ({ node: _node, ...props }) => (
          <div className="table-scroll">
            <table {...props} />
          </div>
        ),
      }}
    >
      {text}
    </Markdown>
  );
}
