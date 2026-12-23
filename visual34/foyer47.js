import {Room} from './rooms45.js'

// The inline club and the full-screen room share furniture, input and disposal.
export class Foyer extends Room {
 build(){
  this.mode='foyer'
  this.min=7;this.max=16
  this.lounge()
  this.furnish('hall')
  this.rot=-.32;this.tilt=.28
  this.target('hall',0,2,0,7,3,5)
  this.jump(-1.6,2.1,0,9.3,true)
  this.run()
 }
 act(){this.model.enter()}
}
