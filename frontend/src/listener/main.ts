import { mount } from 'svelte'
import './listener.css'
import ListenerApp from './ListenerApp.svelte'

const app = mount(ListenerApp, {
  target: document.getElementById('app')!,
})

export default app
