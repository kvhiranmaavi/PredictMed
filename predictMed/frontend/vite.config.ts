import { defineConfig, loadEnv } from 'vite'
import react from '@vitejs/plugin-react'
export default defineConfig(({mode}) => {
  const env=loadEnv(mode,process.cwd(),'')
  return {plugins:[react()],base:'./',server:{port:5173,proxy:{'/api/v1':{target:env.PREDICTMED_BACKEND_URL||'http://127.0.0.1:8001',changeOrigin:true}}}}
})
