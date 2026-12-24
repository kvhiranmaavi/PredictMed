import {createRoot} from 'react-dom/client'
import {PredictMed,type PredictMedProps} from './PredictMed'
/** Use from an existing React or non-React application; no independent login. */
export function mountPredictMed(container:HTMLElement, props:PredictMedProps){
 const root=createRoot(container)
 root.render(<PredictMed {...props} embedded={props.embedded??true}/>)
 return {unmount:()=>root.unmount(),update:(next:PredictMedProps)=>root.render(<PredictMed {...next} embedded={next.embedded??true}/>)}
}
export {PredictMed}
export type {PredictMedProps}
