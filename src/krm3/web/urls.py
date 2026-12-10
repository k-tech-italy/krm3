from django.urls import include, path, register_converter

from .converters import MonthConverter
from .views import (
    HomeView,
    AvailabilityReportView,
    ReportView,
    TaskReportView,
    ReleasesView,
    SavedFilterDeleteView,
    UserProfileView,
    DocumentListView, ScanQRView,
)

register_converter(MonthConverter, 'yyyymm')

urlpatterns = [
    path('', HomeView.as_view()),
    path('home/', HomeView.as_view(), name='home'),
    path('scan_qr/', ScanQRView.as_view(), name='scan-qr'),
    path('availability/', AvailabilityReportView.as_view(), name='availability'),
    path('availability/<yyyymm:month>/', AvailabilityReportView.as_view(), name='availability-report-month'),
    path('report/', ReportView.as_view(), name='report'),
    path('report/<yyyymm:month>/', ReportView.as_view(), name='report-month'),
    path('report/export/<yyyymm:month>/', ReportView.as_view(), {'export': True}, name='export_report'),
    path('task_report/', TaskReportView.as_view(), name='task_report'),
    path('task/<yyyymm:month>/', TaskReportView.as_view(), name='task-report-month'),
    path('task_report/export/<yyyymm:month>/', TaskReportView.as_view(), {'export': True}, name='export_task_report'),
    path('releases/', ReleasesView.as_view(), name='releases'),
    path('missions/', include('krm3.missions.urls')),
    path('profile/<int:pk>/', UserProfileView.as_view(), name='user_profile'),
    path('saved-filters/<int:pk>/delete/', SavedFilterDeleteView.as_view(), name='saved_filter_delete'),
    path('documents/', DocumentListView.as_view(), name='document_list'),
]
