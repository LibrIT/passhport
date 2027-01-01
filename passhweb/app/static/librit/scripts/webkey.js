$(document).ready(function () {
    // Security key in the browser (WebAuthn): the question comes from
    // passhportd, the answer of the key goes back with the form
    var form = $('#webkey')
    var question = JSON.parse(form.attr('data-question')).publicKey
    var adding = !!question.user

    function bytes(text) {
        text = atob(text.replace(/-/g, '+').replace(/_/g, '/'))
        return Uint8Array.from(text, function (c) { return c.charCodeAt(0) })
    }

    function text(buffer) {
        var s = ''
        new Uint8Array(buffer).forEach(function (b) { s += String.fromCharCode(b) })
        return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
    }

    // Not proposed again in this browser
    function never() {
        document.cookie = 'no_webkey=1; path=/; max-age=31536000; samesite=lax' +
                          (location.protocol === 'https:' ? '; secure' : '')
    }

    if (!window.PublicKeyCredential) {
        if (adding) {
            if (form.attr('data-optional')) never()
            window.location.replace(form.attr('data-leave'))
        } else {
            form.hide()
            $('h1').text('No security key in this browser')
            $('#other').attr('open', '')
        }
        return
    }

    question.challenge = bytes(question.challenge)
    if (adding) question.user.id = bytes(question.user.id)
    ;(question.excludeCredentials || []).concat(question.allowCredentials || []).forEach(function (key) {
        key.id = bytes(key.id)
    })

    function send(key) {
        var r = key.response
        var answer = {clientDataJSON: text(r.clientDataJSON)}
        if (adding) {
            answer.attestationObject = text(r.attestationObject)
        } else {
            answer.authenticatorData = text(r.authenticatorData)
            answer.signature = text(r.signature)
        }
        form.find('[name=credential]').val(JSON.stringify({
            id: key.id, rawId: text(key.rawId), type: key.type, response: answer,
            clientExtensionResults: {}}))
        form[0].submit()
    }

    function ask() {
        form.find('.alert').hide()
        form.find('button').prop('disabled', true)
        navigator.credentials[adding ? 'create' : 'get']({publicKey: question}).then(send, function (error) {
            form.find('button').prop('disabled', false)
            form.find('.alert').text(
                error.name === 'InvalidStateError' ? 'This key is already added.' :
                /certificate/i.test(error.message) || error.name === 'SecurityError' ?
                    'Your browser refuses the security keys here: it doesn\'t trust the certificate of this site.' :
                    'No answer from the key. Try again, or use another way.').show()
            $('#other').attr('open', '')
        })
    }

    form.find('button').click(ask)
    $('#notnow').click(never)
    // Login: at once, unless it has just failed. The button is still there
    // for the browsers which want a click
    if (form.attr('data-auto') && !$('.alert:visible').length) ask()
})
