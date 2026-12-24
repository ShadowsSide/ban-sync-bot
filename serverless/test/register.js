// 平台上的 'sdk' 本机没有，测试时换成 fake-sdk.js
import { registerHooks } from 'node:module';

registerHooks({
  resolve(specifier, context, next) {
    if (specifier === 'sdk') return { url: new URL('./fake-sdk.js', import.meta.url).href, shortCircuit: true };
    return next(specifier, context);
  },
});
