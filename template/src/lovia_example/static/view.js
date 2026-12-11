// The notes page: what the assistant wrote down with take_note.
const { lovia } = window;

lovia.registerView('example', {
  title: 'Notes',
  nav: { icon: 'list' },
  async render(el) {
    const draw = async () => {
      const notes = await (await lovia.fetch('/ext/example/notes')).json();
      if (!notes.length) {
        el.textContent = 'Nothing yet. Ask the assistant to take a note.';
        return;
      }
      const list = document.createElement('ul');
      for (const note of notes) {
        list.append(Object.assign(document.createElement('li'), { textContent: note }));
      }
      el.replaceChildren(list);
    };
    await draw();
    // A run may have added one: draw again when it ends.
    return lovia.on('lifecycle', ({ event }) => {
      if (event === 'open' || event === 'run_finished') draw();
    });
  },
});
