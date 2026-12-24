import {defineConfig} from 'vite'
import react from '@vitejs/plugin-react'
export default defineConfig({plugins:[react()],build:{outDir:'dist-embed',lib:{entry:'src/mount.tsx',formats:['es'],fileName:'predictmed',cssFileName:'predictmed'}}})
