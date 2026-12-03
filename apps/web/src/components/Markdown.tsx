import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** Renders a model's Markdown answer. Raw HTML is never rendered (react-markdown's
 *  default), and images are dropped: an answer is shaped by warehouse and log text,
 *  and an image URL would fetch from wherever that text pointed it. */
export default function Markdown({ text }: { text: string }) {
  return (
    <div className="chat-md text-sm leading-relaxed text-slate-700 dark:text-slate-200">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        disallowedElements={["img"]}
        unwrapDisallowed
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer noopener">
              {children}
            </a>
          ),
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}
