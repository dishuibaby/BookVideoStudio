export function modelsWithCapability(provider, kind) {
  const capability = kind === 'audio' ? 'tts' : kind;
  return Object.entries(provider?.declared_models || {})
    .filter(([, capabilities]) => capabilities.includes(capability))
    .map(([model]) => model);
}

export function providerModelOptions(providers, kind) {
  return providers.flatMap((provider) => modelsWithCapability(provider, kind).map((model) => ({
    value: `${provider.id}::${model}`,
    label: `${provider.name} / ${model}`,
    providerId: provider.id,
    model,
  })));
}
