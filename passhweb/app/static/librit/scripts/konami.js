// Only loaded with a bubble of "What's new"
window.konami = ['ArrowUp', 'ArrowUp', 'ArrowDown', 'ArrowDown', 'ArrowLeft', 'ArrowRight', 'ArrowLeft', 'ArrowRight', 'b', 'a']
$(function () {
    var last = []
    // First: the tabs of a page use the arrows too
    document.addEventListener('keydown', function (event) {
        last = last.concat(event.key.length === 1 ? event.key.toLowerCase() : event.key).slice(-window.konami.length)
        if (last.join() === window.konami.join()) $(document).trigger('konami')
    }, true)
})
