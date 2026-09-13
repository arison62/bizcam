from inertia import render   # <-- version Inertia

def index(request):
    return render(request, 'Index', {
        'message': 'Bienvenue sur BizCam !',
        'user': request.user if request.user.is_authenticated else None,
    })