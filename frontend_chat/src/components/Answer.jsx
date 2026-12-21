// A model's answer as formatted text. Raw HTML is ignored and images are not shown.
import Markdown from 'react-markdown';

// Styles for model answers. Tailwind strips the browser defaults, so each element gets its own.
// Raw HTML in an answer is ignored by react-markdown, and images are not shown.
// react-markdown passes a `node` prop that must not reach the page markup
// eslint-disable-next-line no-unused-vars
const styled = (Tag, className, extra) => ({ node, ...props }) => <Tag className={className} {...props} {...extra} />;

const ANSWER_COMPONENTS = {
  p: styled('p', 'mb-3 last:mb-0'),
  ul: styled('ul', 'list-disc pl-6 mb-3 space-y-1'),
  ol: styled('ol', 'list-decimal pl-6 mb-3 space-y-1'),
  h1: styled('h4', 'text-lg font-semibold mt-4 mb-2'),
  h2: styled('h4', 'text-base font-semibold mt-4 mb-2'),
  h3: styled('h5', 'text-sm font-semibold mt-3 mb-1'),
  h4: styled('h5', 'text-sm font-semibold mt-3 mb-1'),
  h5: styled('h5', 'text-sm font-semibold mt-3 mb-1'),
  h6: styled('h5', 'text-sm font-semibold mt-3 mb-1'),
  a: styled('a', 'text-blue-600 underline', { target: '_blank', rel: 'noopener noreferrer' }),
  code: styled('code', 'bg-gray-200 rounded px-1 text-sm break-words'),
  pre: styled('pre', 'bg-gray-200 rounded p-3 mb-3 overflow-x-auto text-sm'),
  blockquote: styled('blockquote', 'border-l-4 border-gray-300 pl-3 mb-3 text-gray-700'),
  img: () => null,
};

export default function Answer({ text }) {
  return (
    <div className="text-gray-900 break-words" data-testid="answer">
      <Markdown components={ANSWER_COMPONENTS}>{text}</Markdown>
    </div>
  );
}
