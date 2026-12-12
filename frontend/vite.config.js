import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// https://vite.dev/config/
export default defineConfig({
  plugins: [react()],
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [{ name: 'material-ui', test: /[\\/]node_modules[\\/](?:@mui|@emotion)[\\/]/ }],
        },
      },
    },
  },
})
