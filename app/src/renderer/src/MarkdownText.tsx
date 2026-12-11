import Markdown from "react-markdown";
import remarkCjkFriendly from "remark-cjk-friendly";
import remarkGfm from "remark-gfm";

/**
 * モデルの答えを Markdown として描く。表・打ち消し線・チェックリスト・URL の自動リンクも扱う。
 * 日本語の文では、かっこや句読点に接した「**」が標準の規則だと強調にならないため、規則を緩める。
 * モデルの出力は信頼しない。react-markdown は生の HTML を描かない。
 */
export function MarkdownText({ text }: { text: string }) {
  return (
    <Markdown
      remarkPlugins={[remarkGfm, remarkCjkFriendly]}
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
