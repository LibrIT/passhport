// Pages before the login
(function () {
    // The last digit of the phone sends the code
    var code = document.querySelector('[data-digits]')
    if (code) code.addEventListener('input', function () {
        var digits = code.value.replace(/\s/g, '')
        if (/^\d+$/.test(digits) && digits.length === +code.dataset.digits && !code.dataset.sent) {
            code.dataset.sent = '1'
            code.form.submit()
        }
    })

    document.querySelectorAll('.copy').forEach(function (button) {
        button.addEventListener('click', function () {
            var pre = button.previousElementSibling
            function done() {
                button.textContent = 'Copied'
                setTimeout(function () { button.textContent = 'Copy' }, 1500)
            }
            function select() {
                // No clipboard (plain HTTP, old browser): the text is selected
                window.getSelection().selectAllChildren(pre)
                if (document.execCommand('copy')) done()
            }
            if (navigator.clipboard) navigator.clipboard.writeText(pre.textContent).then(done, select)
            else select()
        })
    })
})()
