import { build } from 'esbuild';
await build({ entryPoints: ['frontend/src/app.js'], outfile: 'frontend/static/app.js', bundle: true,
  format: 'esm', platform: 'browser', target: ['es2022'], minify: true, legalComments: 'external' });
