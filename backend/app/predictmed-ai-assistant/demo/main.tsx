import { createRoot } from 'react-dom/client';
import { PredictMedAssistant } from '..';

createRoot(document.getElementById('root')!).render(
  <>
    <h1 style={{ font: '600 22px system-ui', color: '#193c50', padding: 24 }}>PredictMed Assistant demo. Select the round button at the bottom right.</h1>
    <PredictMedAssistant mockMode />
  </>,
);
