// Parity shim for brain/BrainLlmContent.ts: `imagePart` takes a Buffer, which
// cannot cross the JSON boundary, so the bytes travel as base64 and are
// rebuilt here. Bound to the module namespace by the bundle entry; fn path
// "__shim.imagePartB64".

export function makeHelpers(M: Record<string, any>) {
  return {
    imagePartB64(b64: string, mediaType: string | null | undefined): any {
      return M.imagePart(Buffer.from(b64, 'base64'), mediaType);
    },
    // toOpenAiInput / toAnthropicUserContent over parts built by the module itself.
    mapParts(
      specs: Array<{ text?: string; b64?: string; mediaType?: string | null }>
    ): any {
      const parts = specs.map((s) =>
        s.b64 !== undefined
          ? M.imagePart(Buffer.from(s.b64, 'base64'), s.mediaType)
          : M.textPart(s.text)
      );
      const openai = M.toOpenAiInput(parts);
      const anthropic = M.toAnthropicUserContent(parts);
      return {
        parts,
        openai,
        anthropic,
        redactedOpenai: M.redactImagePayloads({ model: 'm', input: openai }),
        redactedAnthropic: M.redactImagePayloads({
          messages: [{ role: 'user', content: anthropic }],
        }),
      };
    },
  };
}
