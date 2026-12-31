import { mount } from 'svelte'
import './operator.css'
import OperatorApp from './OperatorApp.svelte'

const app = mount(OperatorApp, {
  target: document.getElementById('app')!,
})

export default app
