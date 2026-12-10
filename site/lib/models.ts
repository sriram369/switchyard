/** Display names for OpenRouter model ids from switchyard.yaml, e.g. "anthropic/claude-haiku-5.5". */

const VENDORS: Record<string, string> = {
  anthropic: "Anthropic",
  google: "Google",
  openai: "OpenAI",
  deepseek: "DeepSeek",
  "meta-llama": "Meta",
  mistralai: "Mistral",
  "x-ai": "xAI",
};

const WORDS: Record<string, string> = { gpt: "GPT", deepseek: "DeepSeek" };

export function prettyModel(id: string): { vendor: string; name: string } {
  const [vendorId, model = vendorId] = id.split("/");
  const vendor = VENDORS[vendorId] ?? vendorId;
  // "gpt-4.1" stays joined; other ids split on hyphens into words.
  const name = /^gpt-/.test(model)
    ? model.replace(/^gpt/, "GPT")
    : model
        .split("-")
        .map((w) => WORDS[w] ?? (/^v\d/.test(w) ? w.toUpperCase() : w.charAt(0).toUpperCase() + w.slice(1)))
        .join(" ");
  return { vendor, name };
}
