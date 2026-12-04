from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

header_font = Font(name='Calibri', bold=True, color='000000')
header_fill = PatternFill(start_color='FAB803', end_color='FAB803', fill_type='solid')
header_alignment = Alignment(horizontal='center', vertical='center', wrap_text=True)
centered = Alignment(horizontal='center', vertical='center')
thin_border = Border(
    left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin')
)
non_workday_fill = PatternFill(start_color='979797', end_color='979797', fill_type='solid')
nwd_fill = non_workday_fill
light_grey_fill = PatternFill(start_color='dddddd', end_color='dddddd', fill_type='solid')
