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
  // Ids split on hyphens into words, but OpenAI writes "GPT-4.1" and "GPT-6 Luna",
  // and Google writes "Flash-Lite".
  const name = model
    .split("-")
    .map((w) => WORDS[w] ?? (/^v\d/.test(w) ? w.toUpperCase() : w.charAt(0).toUpperCase() + w.slice(1)))
    .join(" ")
    .replace(/^GPT /, "GPT-")
    .replace("Flash Lite", "Flash-Lite")
    .replace(/ (\d+)b Instruct$/, " $1B");
  return { vendor, name };
}
