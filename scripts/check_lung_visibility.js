// Paste into the console at http://localhost:8765/?notour=1&q=low&view=1&style=realistic#lung
// after load. Repeat at phone and desktop widths. Reload to restore the original view.
(async () => {
  const c = window.cellviewer, gl = document.querySelector('canvas').getContext('webgl2');
  const sleep = ms => new Promise(resolve => setTimeout(resolve, ms));
  const selectStyle = value => {
    const select = document.getElementById('styleSel');
    select.value = value;
    select.dispatchEvent(new Event('change'));
  };
  const landmark = index => c.scene.featureButtons[index].click();
  document.getElementById('panel').classList.add('collapsed');
  // Capture the ID buffer during the geometry pass. Labels never write into it.
  let fb;
  const clear = gl.clearBufferuiv;
  gl.clearBufferuiv = function (...args) {
    fb = gl.getParameter(gl.FRAMEBUFFER_BINDING);
    return clear.apply(this, args);
  };
  const results = {};
  try {
    const steps = {
      Binding: () => landmark(0),
      Inside: () => landmark(1),
      Focus: async () => {
        document.getElementById('btnFocusVirus').click();
        for (let i = 0; !c.FB.ready && i < 200; i++) await sleep(50);
        if (!c.FB.ready) throw Error('Virus detail timed out');
      },
      Membrane: () => c.preset('membrane', true),
      Fusion: () => landmark(3),
      BindingAgain: () => landmark(0),
      Stains: () => selectStyle('staining'),
      Compartment: () => {
        selectStyle('goodsell');
        const row = [...document.querySelectorAll('.comprow')].find(el => el.textContent.includes('Viral envelope'));
        row.querySelector('[data-go]').click();
      },
      Picked: () => c.selectType(1)
    };
    for (const [name, go] of Object.entries(steps)) {
      await go();
      if (c.cam.anim) Object.assign(c.cam, c.cam.anim.to, {anim: null});
      fb = null;
      c.setDirty();
      await sleep(name === 'Binding' ? 1600 : 590);
      if (!fb) throw Error(name + ' did not draw');
      const width = gl.drawingBufferWidth, height = gl.drawingBufferHeight;
      const pixels = new Uint32Array(width * height * 4);
      const previous = gl.getParameter(gl.READ_FRAMEBUFFER_BINDING);
      gl.bindFramebuffer(gl.READ_FRAMEBUFFER, fb);
      const buffer = gl.getParameter(gl.READ_BUFFER);
      try {
        gl.readBuffer(gl.COLOR_ATTACHMENT2);
        gl.readPixels(0, 0, width, height, gl.RGBA_INTEGER, gl.UNSIGNED_INT, pixels);
      } finally {
        gl.readBuffer(buffer);
        gl.bindFramebuffer(gl.READ_FRAMEBUFFER, previous);
      }
      // Lung pack instance IDs are one-based. Fusion has a separate receptor copy.
      const ids = name === 'Fusion' ? [2, 4] : [1, 3, 5, 6, 7];
      const counts = new Array(8).fill(0);
      for (let i = 0; i < pixels.length; i += 4) if (pixels[i] < 8) counts[pixels[i]]++;
      results[name] = ids.map(id => counts[id]);
      if (gl.getError() || results[name].includes(0)) throw Error(name + ' failed ' + results[name]);
    }
    return results;
  } finally {
    gl.clearBufferuiv = clear;
    console.table(results);
  }
})()
