def lambda_handler(event, context):

    response = event.get('response')
    response.update({
        'autoConfirmUser': True
    })

    # Not print(event): it holds the new user's email address.
    return event