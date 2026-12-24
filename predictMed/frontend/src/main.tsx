import React from 'react'
import {createRoot} from 'react-dom/client'
import {PredictMed} from './PredictMed'
const mode=import.meta.env.VITE_PREDICTMED_MODE==='api'?'api':'demo'
// The one-file preview runs locally with only fictional data.
const offline=location.protocol==='file:'
createRoot(document.getElementById('root')!).render(<React.StrictMode><PredictMed mode={offline?'demo':undefined} initialMode={mode}/></React.StrictMode>)
